"""QLoRA fine-tune a Qwen2.5 base model on dataset/prompted (prompt -> completion rows).

Run this on the NVIDIA machine (RTX 3080 10GB), not on the Mac. Suggested setup (Linux or WSL2):
    pip install torch transformers trl peft bitsandbytes datasets accelerate
    pip install liger-kernel flash-attn --no-build-isolation   # both optional, both help memory

Step 1 - smoke test (10 steps, prints peak VRAM, trains nothing worth keeping):
    python train_qlora.py --smoke
  If it runs out of memory, try in this order: install liger-kernel (its chunked loss avoids the
  ~2.5GB logits spike from Qwen's 152k vocab), then switch to --model Qwen/Qwen2.5-1.5B if you
  were on 3B, then rebuild the dataset with a smaller --chunk-chars.

Step 2 - real run:
    python train_qlora.py --rows-per-level 40 --epochs 1
  --rows-per-level keeps every level represented (rows are picked evenly along each level).
  Training rows are taken from `train`; `val` is used only for the eval loss.

Loss is computed on the completion only (the prompt - brief, settings, context - is conditioning).
"""
import argparse
import collections
import gzip
import json
import random
from pathlib import Path

import torch
from datasets import Dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, TrainerCallback
from trl import SFTConfig, SFTTrainer

HERE = Path(__file__).resolve().parent
DATA = HERE / "dataset" / "prompted"


def load_rows(path, rows_per_level=0, max_rows=0, seed=0):
    by_level = collections.defaultdict(list)
    with gzip.open(path, "rt", encoding="utf8") as f:
        for line in f:
            r = json.loads(line)
            by_level[r["level_id"]].append(r)
    rng = random.Random(seed)
    rows = []
    for lid, rs in by_level.items():
        if rows_per_level and len(rs) > rows_per_level:  # evenly spaced along the level
            rs = [rs[round(i * (len(rs) - 1) / (rows_per_level - 1))] for i in range(rows_per_level)]
        rows.extend(rs)
    rng.shuffle(rows)
    if max_rows:
        rows = rows[:max_rows]
    return Dataset.from_list([{"prompt": r["prompt"], "completion": r["completion"]} for r in rows])


class PeakMemory(TrainerCallback):
    def on_train_end(self, args, state, control, **kw):
        if torch.cuda.is_available():
            gb = torch.cuda.max_memory_allocated() / 2**30
            total = torch.cuda.get_device_properties(0).total_memory / 2**30
            print(f"\npeak VRAM allocated: {gb:.2f} GiB of {total:.2f} GiB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-1.5B", help="base model (not -Instruct)")
    ap.add_argument("--train", default=str(DATA / "train.jsonl.gz"))
    ap.add_argument("--val", default=str(DATA / "val.jsonl.gz"))
    ap.add_argument("--out", default=str(HERE / "runs" / "qlora"))
    ap.add_argument("--max-length", type=int, default=3200, help="measured max sample is ~3.05k Qwen tokens")
    ap.add_argument("--rows-per-level", type=int, default=0, help="0 = all rows")
    ap.add_argument("--max-rows", type=int, default=0)
    ap.add_argument("--eval-rows", type=int, default=150)
    ap.add_argument("--epochs", type=float, default=1.0)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--lora-r", type=int, default=32)
    ap.add_argument("--grad-accum", type=int, default=16)
    ap.add_argument("--smoke", action="store_true", help="10 steps on 64 rows; reports peak VRAM")
    a = ap.parse_args()

    if not torch.cuda.is_available():
        raise SystemExit("No CUDA GPU found. Run this on the NVIDIA machine.")

    tok = AutoTokenizer.from_pretrained(a.model)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    try:
        import flash_attn  # noqa: F401
        attn = "flash_attention_2"
    except ImportError:
        attn = "sdpa"
    try:
        import liger_kernel  # noqa: F401
        liger = True
    except ImportError:
        liger = False
    print(f"attention={attn} liger_kernel={liger}")

    model = AutoModelForCausalLM.from_pretrained(
        a.model, attn_implementation=attn, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16))

    train = load_rows(a.train, a.rows_per_level, 64 if a.smoke else a.max_rows)
    val = load_rows(a.val, rows_per_level=0, max_rows=a.eval_rows, seed=1)
    print(f"train rows {len(train)}, eval rows {len(val)}")

    cfg = SFTConfig(
        output_dir=a.out,
        max_length=a.max_length,
        completion_only_loss=True,            # loss on the completion, not the brief/context
        per_device_train_batch_size=1,
        gradient_accumulation_steps=a.grad_accum,
        gradient_checkpointing=True,
        num_train_epochs=a.epochs,
        max_steps=10 if a.smoke else -1,
        learning_rate=a.lr,
        lr_scheduler_type="cosine",
        warmup_ratio=0.03,
        optim="paged_adamw_8bit",             # optimizer state can page to system RAM
        bf16=True,
        use_liger_kernel=liger,               # chunked cross-entropy: avoids the 152k-vocab logits spike
        logging_steps=1 if a.smoke else 10,
        eval_strategy="no" if a.smoke else "steps",
        eval_steps=200,
        per_device_eval_batch_size=1,
        save_strategy="no" if a.smoke else "steps",
        save_steps=400,
        save_total_limit=2,
        report_to="none",
    )
    trainer = SFTTrainer(
        model=model, args=cfg, train_dataset=train, eval_dataset=None if a.smoke else val,
        processing_class=tok,
        peft_config=LoraConfig(r=a.lora_r, lora_alpha=2 * a.lora_r, lora_dropout=0.05,
                               target_modules="all-linear", task_type="CAUSAL_LM"),
        callbacks=[PeakMemory()])
    trainer.train()
    if not a.smoke:
        trainer.save_model(a.out)
        print(f"adapter saved to {a.out}")


if __name__ == "__main__":
    main()
