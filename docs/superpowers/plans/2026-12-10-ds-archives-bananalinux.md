# Zipped DS games that start at once: BananaLinux (plan B of 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** run-bananads hands a Stored zip on `/data` to BananaDS as it is; compressed archives are unpacked by
`banana-fetch game` into a cache that keeps several games; the DS companion reads a Stored zip's game in place.

**Architecture:** banana-ui's `ZipDir` gives a member's data offset; `nitro::Rom` reads a byte range of a file; the
companion picks in place or the unpacked copy (`romfile`). banana-fetch gains `game` (one game out of an archive, to an
exact file). `nds-unpack` uses it and keeps a least-recently-used cache; `run-bananads` asks `bananads --zip-check`.

**Tech Stack:** C++17 (banana-ui, banana-fetch: zlib, 7zz), busybox ash (launchers), sh test suites.

**Spec:** `docs/superpowers/specs/2026-12-10-ds-archives-design.md`, section 2 and its tests in 3.

**Depends on:** plan A's `bananads --zip-check` contract (stated below). Without it (an older BananaDS) every archive
takes the cache, so this can merge before or after plan A. Do not start before #434 has the maintainers' answer.

## Global Constraints

- `bananads --zip-check <archive>`: `stored <size> <member>` exit 0; `compressed <size> <member>` exit 3; `none` exit 4;
  an older bananads exits 2 (usage). Only exit 0 hands the zip over.
- In place only for a `.zip` (any case) on `/data`'s file system: `stat -c %d` equal to `/data`'s (the companion: the
  same comparison with `stat()`'s `st_dev`). The second card (`/run/sd2`) always takes the cache.
- The game in an archive: the first entry (zip: central-directory order; .7z: 7zz's listing order) whose name ends in
  `.nds`, `.dsi` or `.cia`, any case.
- `banana-fetch game <archive>` prints `stored|compressed <size> <member>`, exit 0; exit 1 with a message on stderr when
  there is no game or the archive is damaged or encrypted. `banana-fetch game <archive> <file>` writes the game's bytes
  to `<file>` (through `<file>.part`, CRC checked, renamed), exit 0, else 1 with nothing left at either name.
- The cache: `/data/bananads/unzipped`, copies named `<archive base>.nds`, `.unzip` present while one is written (the
  companion's `waitUnzipped` relies on it), a copy valid while not older than its archive (as now). Budget 4096 MiB,
  floor 1024 MiB free, as `NDS_CACHE_MB` and `NDS_CACHE_FREE_MB` at the top of `nds-unpack`, overridden by
  `nds_cache_mb` / `nds_cache_free_mb` in `/data/banana/settings.conf`. The floor limits how many other copies are kept,
  never whether a game starts.
- `unpack <archive> <cache> <file>`'s exit codes stay: 0 unpacked whole, 1 no game, 2 failed (nothing left).
- Scripts in `system/rootfs`: busybox ash, POSIX sh plus `local`; they pass `sh -n` and CI's ShellCheck line.
- C++ in `ui/`: tabs; comments say why, with #434; commit subjects "<part>: <what is different> (#434)"; `VERSION`
  and the README's release notes untouched.

## Review Focus

- A `.unzip` left by a power cut in the middle of an unpack: the next start removes it, unpacks, and the companion's
  wait isn't stuck on it. Test in Task 4.
- Files in the cache folder that aren't copies (a stamp whose copy is gone, something put there by hand): eviction
  removes only `*.nds` copies and their own `.used` stamps. Test in Task 4.
- A Stored zip on the second card: the cache, never in place (BananaDS would read it into RAM). Test in Task 5.
- Names with spaces, quotes, `$`, brackets and non-ASCII (`Pokémon [T+Eng] 'x' $y.zip`): every script quotes them.
  Tests in Tasks 4 and 5.
- The handheld's clock lost or jumping (stamps in the future): the started game is never evicted and nothing fails;
  the order among the others may be off. Test in Task 4.

---

### Task 1: a member's place in a zip, and a ROM read from a range of a file

**Files:**
- Modify: `ui/src/zipdir.h`, `ui/src/zipdir.cpp` (`ZipDir::dataAt`)
- Modify: `ui/src/nds/nitro.h`, `ui/src/nds/nitro.cpp` (`Rom::open` with a range)
- Test: `ui/tests/nds-romfile-test.cpp` (dataAt), `ui/tests/nds-rom-test.cpp` (the range)

**Interfaces:**
- Produces:
  ```cpp
  bool ZipDir::dataAt(const ZipEntry& e, uint64_t& off);   // the member's first data byte, from its local header
  bool nitro::Rom::open(const std::string& path, uint64_t off, uint64_t len, std::string* err = nullptr);
  ```
  `Rom::open(path, err)` stays and means the whole file.

- [ ] **Step 1: Write the failing tests**: in `nds-romfile-test.cpp` (its `makeZip`, extended with an optional local
  extra field of N bytes): `dataAt` on the second member of a two-member zip == the offset where its bytes are (read
  them there: equal); with a 28-byte local extra field the offset moves by 28; a local header whose signature is
  wrong → false. In `nds-rom-test.cpp`: the fixture ROM written as `prefix (75 bytes) + ROM + suffix (300 bytes)`;
  `Rom::open(path, 75, romLen)` → the same header, `fileCount()`, and the bytes of one file by path as `openMemory` of
  the ROM; a range past the file's end → false.
- [ ] **Step 2: Run them and see them fail** — `make -C ui tests/nds-romfile-test tests/nds-rom-test`: compile errors.
- [ ] **Step 3: Implement** `dataAt` (read 30 bytes at `e.local`, check 0x04034b50, add the two lengths) and the
  range in `Rom` (`base_` added to every `pread`, `size_` the range's length; `readAt`'s bounds unchanged).
- [ ] **Step 4: Run them and see them pass** — both tests as `run.sh` runs them (see `run.sh` for their arguments).
- [ ] **Step 5: Commit** — "Pokémon companion: a ROM read from a range of a file, a zip member's place (#434)".

### Task 2: the companion reads a Stored zip's game in place

**Files:**
- Modify: `ui/src/nds/romfile.h`, `ui/src/nds/romfile.cpp`, `ui/src/nds/rom.h`, `ui/src/nds/rom.cpp` (`loadRom` from a
  source), `ui/src/main.cpp:3679-3688`
- Test: `ui/tests/nds-romfile-test.cpp`

**Interfaces:**
- Consumes: Task 1's `ZipDir::dataAt`, `Rom::open(path, off, len)`.
- Produces:
  ```cpp
  struct RomSource { std::string path; uint64_t off = 0, len = 0; };   // len 0: the whole file
  // a zip on dataDir's file system whose game (the first .nds/.dsi/.cia entry) is Stored: where its bytes are
  bool romInPlace(const std::string& zip, const std::string& dataDir, RomSource& out);
  std::shared_ptr<RomData> loadRom(const RomSource& src, const std::string& cacheDir, std::string* err = nullptr,
      RomLoadInfo* info = nullptr, const std::function<void(float)>& progress = nullptr);
  ```
  The existing `loadRom(path, ...)` calls the new one with `{ path }`.

- [ ] **Step 1: Write the failing tests** in `nds-romfile-test.cpp`: `romInPlace` on the Platinum Stored zip (a text
  member first) with `dataDir` = the test's folder → true, `off` and `len` where the `.nds` member's bytes are (read
  and compare with `pt`); the deflated zip → false; `dataDir` = `/proc` (another file system) → false; a zip whose
  member is named `GAME.NDS` in `X.ZIP` → true; a zip with no game → false.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Implement** `romInPlace` with `ZipDir` (`entries()`, the first game entry, method 0, not encrypted,
  `csize == size`, `dataAt`, `stat()` of both for `st_dev`), the `RomSource` `loadRom`, and in `main.cpp`: a zipped
  game first tries `romInPlace(rom, "/data", src)`, else `waitUnzipped` as now; the log line names which.
- [ ] **Step 4: Run and see it pass**, then `ui/tests/run.sh` (the companion's pages render from the fixture as before).
- [ ] **Step 5: Commit** — "Pokémon companion: a game in a Stored zip read in place, no unpacked copy waited for (#434)".

### Task 3: `banana-fetch game`

**Files:**
- Modify: `ui/src/fetch/archive.h`, `ui/src/fetch/archive.cpp`, `ui/src/fetch/main.cpp` (the command, the usage line)
- Test: `ui/tests/fetch-test.sh` (a section "one game out of an archive")

**Interfaces:**
- Consumes: `ZipDir::entries()` and `ZipDir::read` as they are (nothing from Tasks 1 and 2).
- Produces:
  ```cpp
  struct GameInfo { std::string member; int64_t size = 0; bool stored = false; };
  Result findGame(const std::string& path, GameInfo& out);                    // zip via ZipDir, .7z via list7z
  Result extractGame(const std::string& path, const std::string& file, const ArchiveOptions& o);
  ```
  and the command lines in Global Constraints.

- [ ] **Step 1: Write the failing tests** in `fetch-test.sh` (Python's zipfile makes the zips, 7zz the .7z when it is
  there, as the section's neighbours do):
  - `game` on a Stored zip (`readme.txt`, then `Game.nds` of 70000 bytes) prints `stored 70000 Game.nds`; a Deflate
    one prints `compressed 70000 Game.nds`; `.dsi` and `.cia` members found; capitals (`G.NDS`) found;
  - `game <zip> <file>` writes bytes equal to the member's (`cmp`), no `<file>.part` left, for Stored, Deflate and .7z;
  - a CP949 and a Shift-JIS member name (the bytes patched in, as the file's existing CP866 case does) → the file
    written under the given name, bytes equal;
  - no game, a damaged zip (cut in the data), an encrypted zip, a CRC that doesn't match (a data byte flipped) → exit
    1, a message, and neither `<file>` nor `<file>.part` left;
  - a .7z whose dictionary is over the memory free (as the file's existing memory check makes one) → exit 1 with the
    memory reason.
- [ ] **Step 2: Run and see it fail** — `sh ui/tests/fetch-test.sh`: the new checks FAIL (usage).
- [ ] **Step 3: Implement** `findGame` (zip: `ZipDir::entries()`, the rule, `stored` = method 0; .7z: `list7z`),
  `extractGame` (zip: `ZipDir::read` into `<file>.part`, its CRC check is `read`'s; .7z: 7zz `e -so` of that member
  into `<file>.part`, after the dictionary check `extractArchive` makes; renamed on success, removed on failure), and
  the command in `main.cpp`.
- [ ] **Step 4: Run and see it pass** — `fetch-test.sh` all green (with 7zz; note the skips without).
- [ ] **Step 5: Commit** — "banana-fetch: game, one game out of an archive to a file of its own (#434)".

### Task 4: nds-unpack: banana-fetch, and a cache that keeps games

**Files:**
- Modify: `system/rootfs/usr/libexec/banana/nds-unpack`
- Test: `system/tests/launchers-test.sh` (the section at "a zipped game is only kept when it unpacked whole" rewritten
  around a stand-in banana-fetch; a new section "the unpacked games kept")

**Interfaces:**
- Consumes: Task 3's command lines.
- Produces (sourced by run-bananads and run-drastic, names kept): `unpack <archive> <cache> <file>` (0/1/2 as now),
  `unpacked <archive> <launcher name>` (prints the copy's path), and the helpers the tests call:
  `cache_make_room <cache> <size in KiB> <file kept>`, `cache_free_kb <cache>` (df's free KiB; tests redefine it).

- [ ] **Step 1: Write the failing tests** with a stand-in `banana-fetch` in `$T/bin` (answers `game` from a file's
  first line, writes N KiB for `game <a> <file>`, fails on demand, records its calls):
  - `unpack`: the copy is the bytes the stand-in wrote, named `<archive base>.nds`; failure → 2, nothing left; no game
    → 1; a stale `.unzip` from before → removed, unpack goes on; an archive named `Pokémon [T+Eng] 'x' $y.zip` works.
  - the cache, with `nds_cache_mb = 4` and `cache_free_kb` returning what the test says: three games of 1 MiB kept; a
    fourth of 2 MiB removes the least recently used (by `.used` stamps set with `touch -d`); the game started is never
    removed; a free floor that only leaves room for one game keeps one; a game bigger than the budget is unpacked alone;
    a stamp dated in the future doesn't make the started game go; a file in the folder that isn't a copy (`notes.txt`)
    and a stamp without its copy are never removed by eviction (a lone stamp may be tidied, a non-copy never); a copy
    older than its archive is unpacked again; starting a kept game stamps it and runs no unpack.
- [ ] **Step 2: Run and see it fail** — `sh system/tests/launchers-test.sh`.
- [ ] **Step 3: Implement** in busybox ash: sizes from `banana-fetch game` (bytes → KiB, rounded up), the copies'
  sizes with `du -k`, LRU order from the `.used` stamps (`ls -t` on the stamps, a copy without a stamp oldest), the
  budget and floor from the constants and settings.conf; `unpack` writes through `banana-fetch game <a> <cache>/.unzip/g`
  then moves it to `<file>`.
- [ ] **Step 4: Run and see it pass**, and CI's script checks: `sh -n` and
  `shellcheck -s dash -S warning -e SC2046,SC2034,SC2164,SC2155,SC1007,SC2088,SC2125,SC2209 system/rootfs/usr/libexec/banana/nds-unpack`.
- [ ] **Step 5: Commit** — "nds-unpack: games unpacked with banana-fetch and kept, the least recently played first to go (#434)".

### Task 5: run-bananads hands a Stored zip on /data to BananaDS

**Files:**
- Modify: `system/rootfs/usr/libexec/banana/run-bananads:197-204`
- Test: `system/tests/launchers-test.sh` (a section "run-bananads: a zip opened in place")

**Interfaces:**
- Consumes: Global Constraints' `--zip-check`; Task 4's `unpacked`.
- Produces: `in_place <rom> <data dir>` in run-bananads (exit 0: hand the zip over), extracted by the test with `fn`.

- [ ] **Step 1: Write the failing tests** with a stand-in `bananads` answering `--zip-check` by exit code: a Stored
  zip on the data dir → 0; the same with exit 3, 4 and 2 (an older bananads) → not; a `.7z` → not; a zip on another
  file system (a folder under `/dev/shm` or `/proc` as the "data dir"'s twin, whichever differs from `$T`) → not; a
  `.ZIP` → 0; the name with quotes and `$` → 0.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Implement** `in_place` and the launcher's choice: `in_place "$ROM" /data && exec /usr/bin/bananads "$ROM"`,
  else `unpacked` as now.
- [ ] **Step 4: Run and see it pass**, `sh -n` and ShellCheck as in Task 4, then the whole `make test` as a user and as
  root with `TZ=UTC` (CI's conditions; on WSL also `vm.mmap_rnd_bits=28`), and `sh system/tests/launchers-test.sh`.
- [ ] **Step 5: Commit** — "run-bananads: a game in a Stored zip on the card started as it is (#434)".

### Task 6: the documents, and the handheld

**Files:**
- Modify: `docs/ARCHITECTURE.md` (the DS launchers' zipped games: in place, the cache), `docs/EMULATORS.md` (the
  launcher contract's archive line), the design's status line (implemented, with the PRs)

- [ ] **Step 1: Edit the documents**, keep their wrapping at about 120 columns.
- [ ] **Step 2: Build an image** with plan A's BananaDS (`BANANADS_VERSION` in `buildroot/package/bananads/bananads.mk`
  pointed at plan A's commit for this build only, not committed) — `make rgds-plus` — and install its
  `banana-rgds-plus-<version>.update.tar` from `banana/updates` (Settings > System > Updates; Previous version goes back).
- [ ] **Step 3: On the RG DS Plus** run the design's measurements again (the scripts under `dev-bench434*.sh` used for
  #434: cold cache, `banana-perf superdrastic`) and the checks: Infinite Space (Stored) to its first frame in about the
  `.nds`'s time, nothing new under `/data/bananads/unzipped`; Pokémon Black (Deflate) ~7.5 s, then another game, then
  Black again with no unpack; a zipped game's save found by SuperDrastic after BananaDS; Power off after sleeping
  resuming a zipped game; a game with achievements identified; the Pokémon companion on Platinum (Stored) and Black
  (Deflate). Record the numbers.
- [ ] **Step 4: Back to the release** (Previous version) and commit the documents — "docs: zipped DS games, in place
  and kept (#434)".
- [ ] **Step 5: The pull request** to `main`: what changes and why (#434's numbers, before and after on the handheld),
  how it was checked (each command and its result), that `bananads.mk`'s pin is the maintainers' to move to plan A's
  merged commit, and that with an older BananaDS every archive keeps taking the cache.
