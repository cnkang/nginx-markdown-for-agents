# Historical census fixture

Recount commit `a5dd35842014759a9a776c9b3f84c3ae7df521fb` with
`python3 tools/stretch/census.py --check`. Use
`make stretch-census-head` to report HEAD in a shallow checkout.

The source commit and repository totals are the same for both measurements.
These corrections change the definitions of two published counts.

| Measurement | Original | Corrected |
| --- | ---: | ---: |
| Fuzz targets | 15 top-level Rust sources | 14 manifest binary targets |
| Performance metadata | 28 files, 4,662 lines, 178,261 bytes | 12 files, 4,646 lines, 168,211 bytes |
| Performance probe payloads | 48 files, 642,369 lines, 11,326,029 bytes | 64 files, 642,385 lines, 11,336,079 bytes |

The fuzz manifest excludes the shared `streaming_utils.rs` source from
its binary declarations. The probe group includes files whose ancestor
directory is named `raw-probes` or ends in `-raw-probes`.

Text lines end at LF. CRLF contributes one line break, and a bare CR
stays within the line. A nonempty final segment counts without an ending LF.
