# Zipped DS games in place: BananaDS (plan A of 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** BananaDS opens the game of a Stored `.zip` in place (mapped, no copy), says through `--zip-check` whether it
can, and reads the ROM it loaded (not the file by its path) for RetroAchievements and `/run/banana/game-id`.

**Architecture:** a zip reader (`src/ziprom.*`) finds the game entry; the ROM mapping moves out of `emu.cpp` into
`src/rommap.*` and learns to map a byte range of a file at any offset with melonDS's zero padding; `Emu::load_rom`
uses both for `.zip`; `main.cpp` gains `--zip-check`; `ra.c` and `companion.cpp` take the loaded ROM's bytes.

**Tech Stack:** C++17 / C (BananaDS), CMake + ctest, melonDS (pinned, patched), rcheevos, Python 3 (CI's zips).

**Spec:** `docs/superpowers/specs/2026-12-10-ds-archives-design.md` (BananaLinux), section 1 and its tests in 3.

**Repository:** `Bananalinux/SuperDrastic`, branch from `release/0.6.0-bananads`, work under `bananads/`. The pull
request goes to `release/0.6.0-bananads`. Do not start before #434 has the maintainers' answer (spec status).

## Global Constraints

- Nothing changes for a `.nds`, `.dsi` or `.cia` file given as it is: the same mapping, the same names, the same logs.
- The game in a zip: the first central-directory entry whose name ends in `.nds`, `.dsi` or `.cia`, any case.
- In place only when: method 0, flag bit 0 clear, compressed size == size, the local header's signature 0x04034b50 at
  the entry's local offset, data at `local + 30 + local name length + local extra length` (the local header's own
  lengths), data range inside the file, 0x200 <= size <= 512 MiB.
- Mapped only when `rom_mappable(path)` (the file on `/data`'s file system, or no `/data`); else read into memory.
- melonDS's buffer: the ROM's bytes, then zeros up to the next power of two (at least 0x1000), the zip's own bytes after
  the member never visible to melonDS; no file page past the end of the file mapped.
- `--zip-check <archive>`: `stored <size> <member>` exit 0; `compressed <size> <member>` exit 3; `none` exit 4 (no game,
  not a zip, encrypted, damaged). `<size>` the member's unpacked size in bytes (central directory, zip64 when there).
- Names stay the archive's base name without its extension (`basename_noext`), as for the unpacked copy today.
- Code style as the files around it (4 spaces in `bananads/`); comments say why, with the report's number (BananaLinux
  #434); commit subjects "BananaDS: <what is different> (BananaLinux #434)", bodies saying what was wrong, what is done,
  how it was checked; `VERSION` untouched.
- The zip reader is a port of BananaLinux's `ui/src/zipdir.cpp` (MIT): its notice added to `THIRD_PARTY.md`.

## Review Focus

- A zip written with a data descriptor (flag bit 3: the local header's sizes and CRC are 0): sizes come from the
  central directory, the member still opens in place. Test in Task 1.
- An archive or member named in capitals (`GAME.ZIP`, `Game.NDS`, `.Zip`): found and opened. Tests in Tasks 1 and 3.
- A directory entry whose name ends in `.nds/`: not the game. Test in Task 1.
- An odd-sized ROM whose member ends exactly at the end of the file's last page and one ending mid-page: padding reads
  zeros, no SIGBUS. Test in Task 2.
- The zip replaced on the card between `--zip-check` and the start (a file copied over SMB): `load_rom` checks again
  and fails with its reason, never maps another archive's bytes as the game. Test in Task 3 (a Deflate zip given
  straight to `bananads`).

---

### Task 1: the zip reader (`src/ziprom.*`)

**Files:**
- Create: `bananads/src/ziprom.h`, `bananads/src/ziprom.cpp`
- Create: `bananads/tests/ziprom_test.cpp`
- Modify: `bananads/CMakeLists.txt` (a test executable, `add_test(NAME ziprom ...)`), `THIRD_PARTY.md`

**Interfaces:**
- Produces, in `namespace bananads`:
  ```cpp
  struct ZipGame { std::string name; uint64_t size = 0, csize = 0, data = 0; uint16_t method = 0, flags = 0; };
  enum class ZipKind { Stored, Compressed, None };
  // the game entry of the archive at path and whether it can be opened in place; why: the reason for None
  ZipKind zip_find_game(const std::string& path, ZipGame& out, std::string* why = nullptr);
  bool is_zip_path(const std::string& path);                 // ends in .zip, any case
  std::string zip_check_line(ZipKind k, const ZipGame& g);   // the --zip-check line, no newline
  int zip_check_exit(ZipKind k);                             // 0, 3, 4
  ```
  `data` is the member's data offset in the file, set for Stored and Compressed.

- [ ] **Step 1: Write the failing tests** in `tests/ziprom_test.cpp`, a `CHECK` macro as `tests/tests.cpp` has, and a
  zip writer of its own (local headers, central directory, end record; options per member: method, flags, a local
  extra field different from the central one, zip64 sizes and offset in extra field 1 with the zip64 end record and
  locator, a data descriptor with zeros in the local header). Each case writes a temp file and calls `zip_find_game`:
  - `stored_game`: `readme.txt` then `Game.nds` (Stored, 0x4000 bytes) → `Stored`, name `Game.nds`, size 0x4000,
    `data` == offset of its bytes (check by reading the file there: equal to the member's bytes).
  - `deflate_game` → `Compressed`, size the unpacked size; `zip_check_line` == `"compressed 16384 Game.nds"`,
    `zip_check_exit` == 3.
  - `encrypted` (flag bit 0) → `None`; `no_game` (`a.txt`, `b.sav`) → `None`; `directory_entry` (`x.nds/` then
    `y.nds`) → picks `y.nds`; `capitals` (`GAME.NDS` in `A.ZIP`) → `Stored`; `dsi_cia` (`t.dsi`, `t.cia`) → found.
  - `local_extra_differs` (local extra 28 bytes, central 0) → `data` past the 28 bytes.
  - `data_descriptor` (bit 3, zeros in the local header) → `Stored` with the central directory's size.
  - `zip64` (sizes 0xffffffff in the entry, real ones in extra 1, zip64 end record) → `Stored`, right size and data.
  - `cut_short`: the file cut inside the end record, inside the central directory, inside the data → `None`.
  - `data_past_end`: a central size larger than the file → `None`; `too_small` (0x100 bytes) → `None`.
  - `not_a_zip` (a `.nds` image) → `None`; `is_zip_path("a.ZIP")`, `!is_zip_path("a.nds")`, `!is_zip_path(".zip")`.
  - `zip_check_line(Stored)` == `"stored 16384 Game.nds"` and exit 0; `zip_check_line(None)` == `"none"`, exit 4.

- [ ] **Step 2: Run them and see them fail**
  Run: `cmake --build build-pc --target bananads-ziprom-test` then `ctest --test-dir build-pc -R ziprom`
  Expected: the build fails (`ziprom.h` missing).

- [ ] **Step 3: Implement `zip_find_game` and the helpers** in `src/ziprom.cpp`: the end record searched from the end
  (the comment can be 65535 bytes), zip64 through its locator; the central directory read whole (bounded: entries and
  size from the end record, refused above 16 MiB); the local header read at the entry's offset for its two lengths.
  Port the reading from BananaLinux `ui/src/zipdir.cpp` (`open`, the zip64 extra field) and note it in
  `THIRD_PARTY.md` (MIT, the notice).

- [ ] **Step 4: Run the tests and see them pass**
  Run: `ctest --test-dir build-pc -R ziprom --output-on-failure`
  Expected: `100% tests passed`.

- [ ] **Step 5: Commit** — "BananaDS: a zip's game found without unpacking it (BananaLinux #434)".

### Task 2: the ROM mapping in a file of its own, and a range at any offset (`src/rommap.*`)

**Files:**
- Create: `bananads/src/rommap.h`, `bananads/src/rommap.cpp`, `bananads/tests/rommap_test.cpp`
- Modify: `bananads/src/emu.cpp` (`map_rom`, `mappable`, `rom_unmap`, `g_maps` move out; `load_rom` calls them),
  `bananads/src/emu.h` (`rom_unmap` declared from `rommap.h`), `bananads/CMakeLists.txt` (`src/rommap.cpp` in
  `bananads`, `bananads-tests`, `bananads-difftest` and the new test)

**Interfaces:**
- Produces, in `namespace bananads`:
  ```cpp
  // the bytes [off, off + n) of the file mapped MAP_PRIVATE, then zero pages up to padded (the next power of two of n,
  // at least 0x1000); the returned pointer is the first byte of the range; null on failure (why: the reason)
  uint8_t* rom_map_range(const std::string& path, uint64_t off, uint64_t n, size_t& padded, std::string* why = nullptr);
  bool rom_mappable(const std::string& path);   // emu.cpp's mappable(), unchanged
  bool rom_unmap(uint8_t* rom);                 // the pointer rom_map_range returned: the whole mapping released
  ```
  `map_rom(path, file_len, map_len)` in `emu.cpp` becomes `rom_map_range(path, 0, file size, map_len)`.

- [ ] **Step 1: Write the failing tests** in `tests/rommap_test.cpp` on temp files of known bytes (`b[i] = i * 7`):
  - `aligned_pow2`: off 0, n 0x10000 → bytes equal, `padded` 0x10000.
  - `unaligned_odd`: off 75, n 0x5123 → `p[0..n)` equal to the file's `[75, 75 + n)`, `p[n..padded)` all zero (the
    file's bytes after the range not visible), `padded` 0x8000.
  - `range_ends_at_eof_mid_page` and `range_ends_at_page_end`: the range's last byte is the file's last → padding read
    to the end without a signal.
  - `unmap`: `rom_unmap(p)` true, again false; `rom_unmap(nullptr)` false; two mappings released in either order.
  - `past_end`: off + n beyond the file → null, `why` set.

- [ ] **Step 2: Run them and see them fail** (`ctest -R rommap`: the build fails, `rommap.h` missing).

- [ ] **Step 3: Implement `rom_map_range`**: reserve `delta + padded` rounded to pages anonymous (`delta` = `off` mod
  page size), map the file pages covering `[off - delta, off + n)` over its start with MAP_FIXED|MAP_PRIVATE, no page
  starting at or past the file's end; zero `[n, end of the last file page)` through the private mapping (one copied
  page); record (returned pointer, mapping start, mapping length) for `rom_unmap`. The background page-cache read
  (`bds-romread`) reads `[off, off + n)` only. Move `map_rom`/`mappable`/`rom_unmap` over unchanged in behaviour.

- [ ] **Step 4: Run all host tests** (`ctest --test-dir build-pc --output-on-failure`): `rommap` passes, and every
  test that passed before still does (the `.nds` path now goes through `rom_map_range`).

- [ ] **Step 5: Commit** — "BananaDS: a ROM mapped from any place in a file (BananaLinux #434)".

### Task 3: `load_rom` takes a zip; `--zip-check`

**Files:**
- Modify: `bananads/src/emu.cpp` (`Emu::load_rom`), `bananads/src/emu.h` (`rom_member()`, `rom_data()`,
  `rom_size()`), `bananads/src/main.cpp` (`--zip-check`, usage line)
- Create: `bananads/tests/zip_smoke.sh`
- Modify: `bananads/CMakeLists.txt` (`ziprom.cpp` in `bananads`, `bananads-tests`, `bananads-difftest`)

**Interfaces:**
- Consumes: Task 1's `zip_find_game`, `is_zip_path`, `zip_check_line`, `zip_check_exit`; Task 2's `rom_map_range`,
  `rom_mappable`.
- Produces on `Emu`: `const std::string& rom_member() const` (`""` for a bare file), `const uint8_t* rom_data() const`
  and `uint32_t rom_size() const` (the loaded cart's `GetROM()`/`GetROMLength()`, null/0 before a game).

- [ ] **Step 1: Write the failing smoke test** `tests/zip_smoke.sh <bananads> <rom.nds> <out dir>` (POSIX sh, Python 3
  for the zips): makes `game.zip` (the ROM Stored after a `readme.txt` member), `GAME.ZIP` (the same, capitals),
  `deflate.zip` (ZIP_DEFLATED); then checks:
  - `--zip-check game.zip` prints `stored <rom size> <rom name>` and exits 0; `deflate.zip` → `compressed ...`, 3; a
    text-only zip → `none`, 4;
  - `--frontend headless` with `headless.frames=300 headless.dump_every=150 save.dir=<dir> wifi.dns=off
    resume.on_start=off` on the `.nds`, on `game.zip` and on `GAME.ZIP` → the three runs' `frame150.ppm` and
    `frame300.ppm` identical (`cmp`), each log saying `300 frames`; the zip runs' log says the ROM was mapped;
  - the same headless run on `deflate.zip` exits non-zero and its log names the reason (compressed);
  - the save of the zip run is named `game.sav` (the archive's base name).

- [ ] **Step 2: Run it and see it fail**
  Run: `python3 stressrom/build.py && sh bananads/tests/zip_smoke.sh build-pc/bananads stressrom/out/dsstress-L5.nds /tmp/zs`
  Expected: FAIL at `--zip-check` (unknown option, usage, exit 2).

- [ ] **Step 3: Implement**: in `main.cpp`, `--zip-check <archive>` before anything else is read, printing
  `zip_check_line` and returning `zip_check_exit`. In `load_rom`, for `is_zip_path(path)`: `zip_find_game`; Stored and
  `rom_mappable` → `rom_map_range(path, g.data, g.size, ...)`; Stored and not mappable → the member's bytes `pread` into
  a `new u8[size]` (as a bare file there); otherwise log `[emu] <zip>: <why> (a compressed game is unpacked by the
  launcher)` and return false. `rom_member_` = the member's name; everything after (cia, console, save names) as for a
  file. `rom_data()`/`rom_size()` from `nds_->NDSCartSlot.GetCart()`.

- [ ] **Step 4: Run the smoke test and the host tests and see them pass** (the same two commands; `ctest` green).

- [ ] **Step 5: Commit** — "BananaDS: a game in a Stored zip opened in place, --zip-check (BananaLinux #434)".

### Task 4: RetroAchievements and game-id from the loaded ROM

**Files:**
- Modify: `bananads/src/ra.h`, `bananads/src/ra.c` (`ra_init`, the identify call), `bananads/src/frontend_kms.cpp:2151`
- Modify: `bananads/src/companion.cpp` (`write_game_id` → a pure `game_id_text` plus the write), `bananads/src/companion.h`
- Create: `bananads/tests/ra_hash_test.c`, `bananads/tests/gameid_test.cpp`
- Modify: `bananads/CMakeLists.txt` (`ra_hash_test` only `if(TARGET rcheevos)`; `gameid_test` always)

**Interfaces:**
- Consumes: Task 3's `Emu::rom_data()`, `rom_size()`, `rom_member()`, `rom_path()`.
- Produces:
  ```c
  void ra_init(const ra_host* host, const char* rom_path, const uint8_t* rom, size_t rom_size);  // ra.h
  ```
  ```cpp
  struct GameIdFacts { std::string rom, member, saves, states; const uint8_t* rom_bytes; size_t rom_size; long pid, started; };
  std::string game_id_text(const GameIdFacts& f);   // companion.h: the file's text
  ```

- [ ] **Step 1: Write the failing tests**:
  - `ra_hash_test.c`: a minimal DS image built in the test (a header with ARM9 at 0x4000 size 0x800, ARM7 at 0x4800
    size 0x400, icon at 0x5000, a SuperCard-free first word, the rest `i * 13`), written to a temp `.nds`; then
    `rc_hash_generate_from_file(h1, RC_CONSOLE_NINTENDO_DS, path)` and
    `rc_hash_generate_from_buffer(h2, RC_CONSOLE_NINTENDO_DS, bytes, len)` both return 1, `h1` non-empty, `!strcmp(h1, h2)`.
  - `gameid_test.cpp`: `game_id_text` on a header with title `"POKEMON PL"`, code `"CPUE"` → lines
    `rom=/data/roms/nds/Pt.zip`, `rom_member=Pt.nds`, `rom_base=Pt`, `rom_size=16384`, `serial=CPUE`,
    `header_title=POKEMON PL`; for a bare file `rom_member=` empty.
- [ ] **Step 2: Run them and see them fail** (`ctest -R "ra_hash|gameid"`: build errors, the new API missing).
- [ ] **Step 3: Implement**: `ra_init` keeps the pointer and size; `rc_client_begin_identify_and_load_game(rc,
  RC_CONSOLE_NINTENDO_DS, NULL, rom, rom_size, on_load, 0)`; `frontend_kms.cpp` passes `emu.rom_data()`,
  `emu.rom_size()`. `write_game_id` builds `GameIdFacts` from the `Emu` and writes `game_id_text` as before (tmp, rename).
- [ ] **Step 4: Run all tests and see them pass** (`ctest --test-dir build-pc --output-on-failure`).
- [ ] **Step 5: Commit** — "BananaDS: achievements and the companion's game-id read the ROM that was loaded (BananaLinux #434)".

### Task 5: CI, the aarch64 build, the documents

**Files:**
- Modify: `.github/workflows/bananads.yml` (a step after "Smoke test": `sh bananads/tests/zip_smoke.sh` on the PC
  build; and in "aarch64 tests and smoke test" the zip run under qemu-aarch64, frames `cmp` equal to the `.nds` run)
- Modify: `bananads/README.md` (the table's "Saves"/"Core" rows: a Stored zip opens in place), `bananads/docs/SETTINGS.md`
  (`--zip-check` with the command-line options)

- [ ] **Step 1: Run the workflow's steps locally** as the PC (ctest, smoke, `zip_smoke.sh`, direct=on/off, difftest)
  and aarch64 (build, `bananads-tests` and the zip smoke under `qemu-aarch64 -L /usr/aarch64-linux-gnu`) and a
  `-DBANANADS_2D=OFF` build. Expected: all pass, `zip_smoke.sh` included.
- [ ] **Step 2: Edit the workflow and the documents**, run `actionlint` or `python3 -c 'import yaml,sys;
  yaml.safe_load(open(sys.argv[1]))' .github/workflows/bananads.yml` to see it parses.
- [ ] **Step 3: Commit** — "BananaDS: zipped stress ROM in CI, the zip in the documents (BananaLinux #434)".
- [ ] **Step 4: The pull request** to `release/0.6.0-bananads`: what changes and why (the #434 numbers), how it was
  checked (each command and its result), that nothing reaches it until BananaLinux's launcher (plan B) sends zips.
