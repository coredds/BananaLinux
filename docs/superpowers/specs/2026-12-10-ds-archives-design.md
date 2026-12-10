# Zipped DS games that start at once: design (#434)

Status: design, for the maintainers' word on #434 before any code: their answer is a gate for both repositories, and
the cache's two numbers (4 GiB, 1 GiB free) are provisional until then. Two repositories: BananaDS (SuperDrastic,
`bananads/`) and BananaLinux (the launcher, its cache, the DS companion). Points marked "(the author's call)" were
settled after a builder's read of this document.

## Why

#434: "BananaDS games start slowly, the bigger the ROM the slower; SuperDrastic is fine." Measured on an RG DS Plus
(BananaOS 0.7.0, 1 GB RAM, the CPU as banana-perf superdrastic sets it for a launch, the file cache dropped before each
run, a 126-game library that is all zips):

| What | Time |
|---|---|
| run-bananads' unpack (busybox unzip) of a Stored 256 MB zip | 9.21 s, again 9.44 s after another game |
| the same game started again, its unpacked copy kept | 0.01 s |
| BananaDS's own start on the unpacked file, the ROM mapped to the first frame | 0.28 s |
| busybox unzip of a Deflate 256 MB zip (130 MB) / of a Deflate 512 MB zip (182 MB) | 12.09 s / 20.87 s |
| reading the 256 MB Stored zip, nothing written | 4.24 s |
| inflating the Deflate 256 MB zip, nothing written: busybox unzip / 7zz / zlib | 8.19 s / 3.75 s / 3.39 s |
| banana-fetch unpack (zlib), synced: Deflate 256 MB / Stored 256 MB | 7.34 s / 9.08 s |

The emulator starts in a third of a second; the wait is run-bananads copying the game out of its zip onto the card
(BananaDS opens files only), and the cache keeps one game, so any other zipped game in between means the whole copy
again. DraStic reads zips itself, which is why SuperDrastic doesn't wait.

The library: 94 of the 126 zips are Stored (no compression: the ROM's bytes lie in the zip as they are), 32 Deflate
(among them the largest, 512 MB); every zip holds one member; 117 ROMs are a power of two in size, 9 are not
(translations and hacks); no member's data starts on a page boundary (44 to 118 bytes into a 4 KiB page, after its
local header).

## What it should be

- A Stored zip's game starts as fast as a bare .nds: no copy, nothing written to the card.
- A compressed archive (Deflate zip, .7z) is decompressed once, quickly, and kept: going back to a recent game doesn't
  decompress it again.
- Everything keyed by the game's name stays as it is: saves, resume states, nds-saves, bananad's Power off after
  sleeping, RetroAchievements, the companions, the per-game settings.

Not goals: zip support in SuperDrastic (DraStic has it); other systems' archives; decompressing faster than zlib.

Anti-goals, a failure even if the start got faster: RAM taken by a ROM where the card could hold it (the kernel ended
BananaDS for that before: the reason ROMs are mapped); a game started from bytes that aren't its own (a zip's header
read as the ROM's, a CRC not checked when decompressing); a removable card's ROM mapped (pulling it out kills the
emulator: SIGBUS); a cache that fills the card.

## Approaches

- **X, chosen: each part does what it already owns.** BananaDS opens a Stored zip member in place (an emulator's
  ability: it maps ROMs already). BananaLinux's launcher keeps the cache it already keeps, unpacks the rest with
  banana-fetch (already in the image, tested by fetch-test) and keeps several games. The companion reads a Stored
  game in place with the zip reader banana-ui already has.
- Y, BananaDS owning every archive (Deflate unpacked into a cache it manages, its own progress screen): one place, but an
  emulator deciding how much of the card to use, .7z still the launcher's (7zz), the companion still waiting on another
  process, and the largest change to review in the emulator.
- Decompressing into RAM (no cache): saves only the write (~4 s of 7.3) for 256 to 512 MB of the 1 GB, at every start.
- Starting the game while its archive is still being decompressed: a DS game reads its file system from anywhere early
  on; it would need fault-driven loading and restart points in the deflate stream. Out of proportion.
- Only a bigger cache, or only Stored zips in place: each leaves one of the two cases as slow as now.

## The design

### 1. BananaDS (SuperDrastic repository, `bananads/`, on `release/0.6.0-bananads`)

**A zip member in place.** `Emu::load_rom` takes a path ending in `.zip` (any case):

1. The archive's central directory is read (the end record, zip64's locator and record when present, every entry's
   name, method, flags, sizes and local header offset). The game is the first entry, in the central directory's
   order, whose name ends in `.nds`, `.dsi` or `.cia` (any case): the rule banana-ui's romHeader already follows.
2. In place only when that entry is Stored (method 0), not encrypted (flag bit 0), its compressed size equals its size,
   its local header (signature 0x04034b50) is where the central directory says, and its data
   (`local + 30 + name length + extra length`, both lengths from the *local* header: they may differ from the central
   directory's) lies inside the file. Sizes are bounded as `map_rom` bounds a .nds (0x200 to 512 MiB).
3. Mapped as `map_rom` maps a .nds when `mappable()` (the zip on `/data`'s file system): MAP_PRIVATE, so the ROM starts
   at `base + (data offset mod page size)` of a mapping of the file from the page holding the data's start; melonDS is
   given that pointer. The padding melonDS expects (the next power of two, zero-filled; `map_rom` does it with
   anonymous zero pages) must be zeros here too: the bytes after the ROM in its last page are the zip's own (the
   central directory) and are zeroed in the private mapping (one copied page), and the rest is anonymous zero pages.
   No file page past the end of the file is mapped (SIGBUS). `rom_unmap` finds the mapping by the pointer melonDS
   gives back (patch 0015) and unmaps the real start and length. The background read that fills the page cache reads
   the member's range only.
4. Not mappable (a zip on the second card): the member is read into memory, as a .nds there is today.
5. Anything else (compressed, encrypted, no game, damaged): a clear error in the log, BananaDS exits non-zero. The
   launcher never sends those (below), so this is a guard, not a path.
6. `.dsi` and `.cia` members go through the same code after the bytes are found (`cia_parse` already works on a buffer).

The zip reader is a port of banana-ui's `ui/src/zipdir.cpp` (MIT, the same authors; noted in BananaDS's THIRD_PARTY
as other ported code is), trimmed to listing and locating: one well-tested reading of the format in both repositories.

**`bananads --zip-check <archive>`** prints the entry the rule above picks and whether it can be opened in place:
`stored <size> <member name>` (exit 0), `compressed <size> <member name>` (exit 3), `none` (exit 4: no game in it, or
not a zip, or encrypted, or damaged). `<size>` is the member's size in bytes as the central directory gives it (its
unpacked size), the name is the rest of the line as stored. The launcher asks BananaDS whether to hand it the zip, so
that choice and the emulator's ability can't disagree. (The author's call: a size on both lines, so the contract,
pinned into a BananaDS release, needn't change again.)

**Everything that read the ROM by its path reads the ROM BananaDS loaded:**

- RetroAchievements (`ra.c`): `rc_client_begin_identify_and_load_game` is given the ROM's bytes and length instead of
  the path, for every game (zip or not: one path through it). rcheevos hashes a DS ROM from a buffer with the same
  `rc_hash_nintendo_ds` (rhash/hash.c: `rc_hash_file_from_buffer` for RC_CONSOLE_NINTENDO_DS); a host test holds the
  two equal.
- `/run/banana/game-id` (`companion.cpp`): the header and the size from the loaded ROM, not from `fopen(rom)`; `rom=`
  the path the launcher gave, and for a zip `rom_member=` the member's name (the field COMPANION-SPEC v1 has for it).
- Names (`game_`, the save, the states, `SetupDirectBoot`): `basename_noext` of the zip, the same name the unpacked
  copy has today, so nothing a player has moves.

### 2. BananaLinux

**run-bananads.** For a `.zip` (any case) on `/data`'s file system (`stat -c %d` equal to `/data`'s: the rule
`mappable()` applies) for which `bananads --zip-check` exits 0: `exec /usr/bin/bananads "<the zip>"`. Every other
archive (compressed, `.7z`, the second card, a BananaDS without `--zip-check`, which exits 2 with its usage) goes to
the cache as now. The rest of the launcher already works on the menu's path (`$1`, `BANANA_ROM`).

**nds-unpack: banana-fetch, several games kept.**

- A new banana-fetch command for one game out of an archive (the author's call: `unpack` writes every member under names
  it changes on the way - a code-page guess for names that aren't UTF-8, characters the card refuses, clashes - so a
  member can't be found again by its stored name, and `inspect` gives sizes rounded for people):
  - `banana-fetch game <archive>` prints `stored|compressed <size> <member name>` for the game (zip: the first entry,
    in the central directory's order, ending in .nds, .dsi or .cia, any case: BananaDS's rule; .7z: the first such
    entry as 7zz lists them) with its exact unpacked size in bytes, exit 0; exit 1 with a message when there is no
    game, or the archive is damaged or encrypted.
  - `banana-fetch game <archive> <file>` writes that member's bytes to `<file>` itself (beside it as `<file>.part`, the
    CRC checked, then renamed), whatever its name in the archive: no name the card could refuse is ever written (#428's
    CP949 and Shift-JIS names included). Zips through banana-ui's ZipDir (zlib), .7z through 7zz with the memory check
    `extractArchive` has (the dictionary and 64 MB within the free memory: a .7z needing more fails with that reason
    instead of the kernel ending the decompressor).
- nds-unpack uses it in place of busybox's unzip, its python fallback (#428) and 7zz called directly: the size first,
  for the cache, then the game straight to `<archive base>.nds` (the name the copy has today), with `.unzip` there while
  it is written, as now (banana-ui's waitUnzipped looks for it).
- A cache that keeps games: each start of a game from the cache stamps it as used (a `<name>.used` file's time: the
  copy's own time stays the "is it newer than its archive" check that run-bananads and banana-ui's waitUnzipped
  share). Before unpacking a game of size S, the least recently used other copies are removed until the cache plus S is
  within the budget and the card's free space minus S stays at the floor; the game being started is never removed.
  Budget 4 GiB, free floor 1 GiB, as two named numbers at the top of nds-unpack (provisional, see the status),
  overridable by `nds_cache_mb` and `nds_cache_free_mb` in settings.conf for the few who want otherwise: no Settings
  row.
- The floor decides how many other games are kept, never whether a game starts (the author's call: a card nearly full
  starts a compressed game today, and must go on doing so). When every other copy is gone and the game still breaks the
  budget or the floor, it is unpacked anyway, as today with its single copy; only a write that fails (the card full)
  fails, saying so, with nothing left half-written, as the full-card checks in launchers-test.sh hold now.

**The DS companion (banana-ui).** `romfile` decides where the game's bytes are with the same rule: a zip on `/data`
whose chosen member is Stored is read in place (`ZipDir` gains the member's data offset from its local header;
`nitro::Rom::open` gains an offset and a length: every read is already a `pread` at an offset); otherwise it waits
for the unpacked copy as now (`waitUnzipped`). banana-ui decides with its own `ZipDir`, not by running bananads: the
same rule, both sides tested against the same cases (below).

### 3. What's checked, and where

BananaDS (`bananads/tests`, in CI's host tests and its smoke steps):

- the zip reader on zips the test writes itself: Stored; Deflate (reported compressed); encrypted; no game; a
  non-game member before the game (the game is picked); zip64 records; a local header whose extra field differs from
  the central directory's; cut short (end record, central directory, data); a data range past the end of the file;
  `.dsi` and `.cia` members;
- in place: the bytes melonDS gets equal the member's, for a power-of-two size and an odd size, with the padding all
  zeros and the zip's own bytes after the ROM not visible; the mapping released through `ROMRelease`; on a "not
  mappable" path the member read into memory;
- RetroAchievements: the hash from the loaded ROM equals rcheevos's hash of the same .nds file (the stress ROM and
  ds2dtest);
- `--zip-check`'s output and exit codes for each case above;
- the workflow: the stress ROM in a Stored zip (made with Python's zipfile) runs headless with frames identical (`cmp`)
  to the bare .nds, also through `headless.direct` and on aarch64 under qemu; a Deflate zip exits non-zero with its
  message.

BananaLinux (`system/tests/launchers-test.sh`, `ui/tests`):

- run-bananads hands a Stored zip on `/data` to bananads as it is (a stand-in bananads records its arguments and
  answers `--zip-check`); a Deflate zip, a .7z, a zip on the second card and a bananads without `--zip-check` go
  through the cache;
- `banana-fetch game` (`ui/tests/fetch-test.sh`): the game picked and its exact size for a Stored zip, a Deflate zip, a
  .7z, a zip whose first member isn't a game, a .dsi and a .cia; the bytes written equal the member's; a CP949 and a
  Shift-JIS member name written to the given file; no game, damaged, encrypted, a CRC that doesn't match: exit 1 and no
  file left; the .7z memory check;
- nds-unpack with it: the game named after its archive and whole (cmp); a full card (as the existing full-card checks
  do it);
- the cache: a second and a third game kept; the least recently started removed first at the budget; the started game
  never removed; the free floor keeping fewer games; a game too big for the budget or the floor still unpacked alone
  when the card holds it; an archive newer than its copy unpacked again; the settings.conf overrides;
- the companion: `nds-romfile-test` reads a Stored zip in place (the header, a file by path, the same bytes as from the
  .nds) and a Deflate zip through the unpacked copy; `ZipDir`'s data offset on zip64 and on a differing extra field.

On an RG DS Plus (and an RG DS when one is at hand), BananaOS with both changes, the same measurements as above:

- Infinite Space (Stored, 256 MB): to the first frame in about the time of the bare .nds (from ~9.5 s); nothing written
  under `/data/bananads/unzipped`;
- Pokémon Black (Deflate, 256 MB): its first start ~7.5 s (from ~13 s), then another game, then Black again: no unpack;
- a zipped game's save found by SuperDrastic after BananaDS (nds-saves), Power off after sleeping resuming it, a game
  with achievements identified as before, the Pokémon companion on a Stored zip (Platinum) and a Deflate one (Black).

## Order of the work

1. This design on #434, for the maintainers' word (whether they want it, the budget's numbers). Nothing is written in
   either repository before it; what they change comes back into this document first.
2. BananaDS: the zip reader, in place, `--zip-check`, RetroAchievements and game-id from the loaded ROM; its pull
   request to `release/0.6.0-bananads`. Nothing changes for a .nds, and nothing sends BananaDS a zip until step 3.
3. BananaLinux, once a BananaDS with step 2 is pinned in `buildroot/package/bananads/bananads.mk`: the launcher, the
   cache, the companion. Its launcher falls back to the cache when `--zip-check` isn't there, so the order of merging
   can't break a build.

## Left to the builder

- How the zip reader is laid out in BananaDS's sources, and the trimming of the port.
- The exact page arithmetic of the in-place mapping, within the constraints in 1.3.
- How the cache's least-recently-used order is computed in shell (busybox ash), within 2.
- The names of the test helpers and stand-ins.
