# Geometry Dash level data collection

All 46 requested levels were downloaded from the public Geometry Dash servers on November 19, 2026. Folders follow your requested theme and difficulty groupings.

## Included for each level

- **level_data.txt**: complete decoded Geometry Dash level string, including level settings and object/trigger records. This is the actual level data, not a description or video. The bytes are preserved exactly after decoding the server's compressed data. Records are separated by semicolons; each record contains comma-separated property IDs and values.
- **server_response.txt**: original download response, including the compressed, Base64-encoded level string in field 4 and all returned server fields.
- **metadata.json**: level ID, current publisher name, current rating, description, song references, version, object-record count, source URL, and file hashes. Original numeric server fields are preserved (field 4 is in server_response.txt).

**INDEX.md** lists all selected levels and links to their data folders and public level pages. **manifest.json** provides the same inventory for programs.

## Matching and rating notes

- “Fify Gizzy,” corrected by you to “fifi glizzy,” matched **fifiglizzy by cerufiffy (87348301)**.
- “Jaw Breaker” matched **Jawbreaker by ZenthicAlpha (6939821)**, the Nine Circles level.
- “Screamroom” matched **screamroom by GMD Condor (10045444)**, as identified in the earlier conversation. Other creators have levels with the same name.
- “Tech City” matched **the RealLazerBlast level published by WolfenGD, now wlfn (33184361)**.
- **Tech City and Circulatum currently have Medium Demon ratings.** Both remain in your requested Hard Demon folders; their current ratings are recorded in the metadata and index.
- Nuclear Nacho now publishes under **Draykonic**. The MeatMelter and MeatGrinder IDs match the originals.
- Names, publisher names and ratings reflect the downloaded server responses. Theme labels are your groupings, not a fresh classification.

## Verification and use

All 46 responses contained the selected level ID and nonempty level data. Each payload was successfully decoded; every object record has paired property IDs and values. Saved files were checked against their SHA-256 hashes and the original compressed payloads. The levels were not play-tested in Geometry Dash.

These are data files for inspection, analysis or use with compatible tools. They are not an in-game save file or an automatically installed level pack. Audio files and game assets are not included; song IDs and other references are preserved.

## Sources and format references

- Download source: https://www.boomlings.com/database/downloadGJLevel22.php (POST requests with the selected levelID)
- Catalogue source: https://www.boomlings.com/database/getGJLevels21.php
- Server field documentation: https://boomlings.dev/resources/server/level
- Encoding documentation: https://github.com/gd-programming/gd.docs/blob/main/docs/topics/levelstring_encoding_decoding.md

Each level's public page is linked in INDEX.md and metadata.json.
