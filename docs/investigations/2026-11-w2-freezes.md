# Pokémon White 2 freezes (user report, 2026-11-03)

A user on BananaOS 0.5.2.2 (RG DS Plus) reported two freezes in Pokémon White 2:

1. **BananaDS**: "sometimes the game completely freezes when I switch Pokémon during a battle".
2. **DraStic (SuperDrastic)**: "the game freezes whenever the console wakes up from sleep mode".

They sent their `banana/logs` folder. Both were then tested on an RG DS (non-Plus) with 0.5.2.2, using Black 2
(the same engine as White 2) and an in-game Black 2 save. For most runs a test process held 2.2 GB of RAM, so
the RG DS had about the Plus's free memory.

**Status: BananaDS freeze reproduced and narrowed to melonDS's JIT, not fixed. DraStic stall not reproduced.**
This document is the findings. No code change is in this PR.

**Update 2026-12-12:** the `jit.timing = exact` row below never ran, and `bef6d71` was never published. melonDS
#2813 is now the leading suspect, with a fix waiting on hand-run checks. See "Update (2026-12-12)" at the end of
section 1.

## 1. BananaDS: frozen Pokémon switch in battle

### What it looks like

In a wild battle you tap POKéMON, then a Pokémon in the party list, and nothing more happens. The party list
stays up and doesn't answer taps or buttons, while the top screen keeps animating. The BananaDS menu still works.
The shipped BananaDS then logs one line per slice:

```
ARM9: data abort (0207057E)
ARMv5 PC in non executable region 02FE3624
ARMv5 PC in non executable region 02FE3624
...
```

It wrote **944 MB in 18 minutes** to `banana/logs/bananads/bananads.log`. Left running, a frozen game can fill
the card.

### What happens (a debug build logged the address and the protection unit)

```
ARM9: data abort at 00000014 (PU_Map 00, CPSR 2000003F, control 0005707D, data RW 15111111,
      regions 04000033 0200002B 027FF017 08000035 02FE001B 0100002F FFFF001D 02FFF017)
ARM9: data abort (0207057E)
[jit] ARM9 code under the DTCM at 02FE3620: run from main RAM
ARM9: data abort at 00000000 ...  (02FE362C)
ARM9: data abort at 00000550 ...  (02FE3630)
...
ARM9: prefetch abort (02FE363C)
```

1. At the tap on a Pokémon, Thumb code at about `0x0207057A` (system mode) reads **address `0x14`: a null
   pointer + 0x14**. No protection region covers address 0, so the read aborts. A real DS does the same with
   these regions, so the emulation is right at this point. The pointer itself is wrong.
2. The game's abort handler (NitroSDK, through the BIOS vector) runs code at `0x02FE3620`. That is under the
   ARM9's DTCM, which B2W2 moves to `0x02FE0000`. It aborts again and again and stops. In the shipped JIT this
   shows up as "PC in non executable region", because the JIT's code-region setup classifies the address as
   DTCM.

So the real bug is **a pointer that is null when the party screen uses it**. Something earlier in the emulation
went differently from a DS.

### What decides it (RG DS, 0.5.2.2, Black 2 on Route 6)

A round is: a wild battle seen on the bottom panel (counted by a detector, see the kit), switch twice, run away.

| BananaDS | result |
|---|---|
| JIT, defaults, 3 fresh sessions | froze at the 3rd–4th switch (in the 2nd battle) every time |
| ~~JIT, `jit.timing = exact` (cycle-exact timing)~~ **never ran: these BananaDS builds don't read `jit.timing` (update below), so this was the defaults again** | froze the same way |
| JIT, `jit.ldm_mainram = off` | froze the same way |
| **interpreter** (`jit = off`) | 3 battles, about 8 switches, no abort |
| state loaded in battle, then the switch (JIT) | no freeze in 14 tries (a load empties the JIT's code cache) |

So it's the **JIT** (melonDS's or BananaDS's patches to it). ~~It's not its block timing,~~ and not `ldm_mainram`.
(2026-12-12: the block timing was never tested, see the update below.)

**Correction.** An earlier draft of this investigation blamed `jit.ldm_mainram`, and before that a DTCM fix.
Both were wrong. Rounds without a battle had been counted as battles, and a fix that only removed the error
line had been taken for a fix of the freeze. Count battles, and check that the game still answers.

### Next steps

- Bisect the JIT's own options (`docs/SETTINGS.md` `jit.*`) and BananaDS's melonDS patches with the counted
  session below. One data point is about 3 minutes when it freezes, about 10 when it doesn't (use ≥ 3 battles).
- Try upstream melonDS's JIT at the pinned commit without BananaDS's patches. If it freezes too, it's an
  upstream bug (search melonDS issues for B2W2 + JIT).
- With the debug build: find who writes the pointer the code at `0x0207057A` loads (break on the abort,
  dump the registers and the stack).

### Also prepared (SuperDrastic, local branch, not pushed)

SuperDrastic branch `fix/jit-dtcm-code` (one commit, `bef6d71`, on top of the shipped `d941c8f`) adds melonDS
patch `0430-ARMJIT-code-fetches-ignore-the-DTCM.patch`. With it, the JIT skips the DTCM for code addresses (as
the hardware and the interpreter do), and a one-time `[jit] ARM9 code under the DTCM at …` line marks the case.
**It does not fix the freeze.** It does end the 944 MB log loop, and it gives a cheap marker. Its commit message
still claims a fix and must be corrected before it goes anywhere.

(2026-12-12: that branch and commit were never published. Neither Bananalinux/SuperDrastic nor coredds/SuperDrastic
has them, and the change isn't in BananaDS. The 944 MB log loop is still there.)

### Update (2026-12-12): melonDS #2813

**The `jit.timing = exact` row never ran.** BananaDS reads `jit.timing` only in BananaJIT builds. SuperDrastic's
`bananads/src/emu.cpp` reads it inside `#ifdef BANANADS_JIT` (lines 766-794 at `d941c8f`, the BananaDS in 0.5.2.2).
BananaOS builds BananaDS with `-DBANANADS_JIT=melonds` (`buildroot/package/bananads/bananads.mk`), so the setting was
ignored. That row was a fourth session with the defaults, and the JIT's timing was never ruled out.

**`bef6d71` was never published** (see "Also prepared" above).

**The leading suspect is now melonDS #2813**, an upstream issue, open and not merged. melonDS's ARM64 JIT charges
other cycles than the interpreter. #2813 reports the register-jump functions; its author's branch fixes those and
three more places:
- the register-jump functions (`Gen_JumpTo9`/`Gen_JumpTo7`), the one #2813 reports: a `bx lr` back into main RAM
  costs 16 cycles instead of 4, so every function return makes the ARM9 pay 3-4 times what it should;
- an instruction whose condition fails;
- the ARM7's multiplies;
- Thumb MUL.

Upstream's report has The World Ends With You freezing in its opening credits on the ARM64 JIT with a prefetch abort,
while the interpreter and the x64 JIT play them through. That is the same shape as this freeze: the JIT freezes, the
interpreter doesn't, and it ends in aborts. A JIT that charges other cycles than a DS changes the game's timing, and a
race in the game can then go the other way (the null pointer above). That is a fit, not a proof.

**The fix**: SuperDrastic fork coredds/SuperDrastic, branch `bananads/foundation`. melonDS patches 0450-0453 port the
four commits of the fix on #2813's author's branch (onnie81's `arm64-jit-branch-cycles`). 0454 is BananaDS's own: an
instruction whose condition fails charges its regular cycles. The same branch moves BananaDS's melonDS from `906e9ebb`
to upstream master `068ef390`. In the SuperDrastic repository, the patches are
`bananads/patches/melonds/0450-*.patch` to `0454-*.patch`, and the results are in
`bananads/docs/superpowers/results/2026-12-2813.md` (the hand runs in `2026-12-2813-owner-runs.md` beside it). Those
paths stay the same when the branch is merged and the fork's branch is gone.

What was checked:
- `bananads-thunkcheck` calls the register-jump functions directly and compares them with the interpreter's `JumpTo`
  on a game's state. Without 0450 it found 608 of 704 ARM9 cases and 192 of 384 ARM7 cases wrong (Mario Kart DS,
  Platinum). With it, none, on the RG DS Plus and under qemu. Black 2, Spirit Tracks and the stress ROM also show none.
- `bananads-jitcycles` compares a compiled block with the interpreter stepping the same instructions from the same
  state: cycles, registers, CPSR. On the stress ROM, 389 of 948 cases differed before 0451 and none with 0451-0454.
  Black 2, Platinum and Spirit Tracks on the handheld also show none.
- Both checks first caught a JIT broken on purpose.
- The device check on the RG DS Plus passed in its quick and full sizes. It compares every patch switch off against on
  and checks that runs repeat. The first full run's one failure was a game started from the menu during the run; the
  second, undisturbed, had none (0 of 87 failed).
- The speed cost, headless, against the shipped source built the same way (that second full run): Black 2 2.9%
  slower, Mario Kart DS 6.5%, TWEWY 1.6%, Platinum 0.9%; Spirit Tracks 1.6% faster. Black 2 still runs at about twice
  full speed.

**Not proven yet: that it fixes this freeze.** That needs the hand runs on an RG DS Plus, listed in
`bananads/docs/superpowers/results/2026-12-2813-owner-runs.md`:
- the shipped build first, then the fixed one;
- TWEWY's credits;
- the counted session above, on Black 2 at Route 6;
- #270's White save in Castelia Gym.

If the fixed build stops the freeze, a build at `068ef390` without 0450-0454 tells the pin move apart from #2813's fix.
That build is on the handheld (`/data/.research/bin/bananads-pre2813`, `--version` `BananaDS 0.1.0 (4fe3069-pre2813)`),
and the sheet's optional step 4 runs it. The pin move alone is an unlikely cause: without the fixes it gave the same
main RAM as the old pin for 1800 frames in all six games tried, and of upstream's 11 commits between the pins only
`497aa6cd` (`SqrtDone`) reaches a DS game on Linux.
If the freeze stays, the per-patch switches bisect it next.

## 2. DraStic: "freezes after waking from sleep" — not reproduced

What the user's logs show (`superdrastic.log*`, `sleep.log`, `banana-ui.log.1`):

- **Sleep itself was fine.** After every wake, DraStic presented 60 frames a second.
- The freezes came after **loading a save state from the in-game menu** (the user loads slot 0 right after
  waking, so it looks like a sleep bug to them). The top screen then got no new frames for about 38 s, and
  DraStic didn't call `gettimeofday` for 1–3 s at a time (the `[clock] a +N s gap` lines from #64's fix). The
  CPU was about 10% busy, so DraStic was waiting, not working.
- In their logs, the 3 loads followed by reopening the menu within about 2 s stalled; the 2 loads without a
  reopen did not. New Super Mario Bros loaded states many times and never stalled.
- DraStic exit status 137 is the normal quit (SIGKILL), not a crash.

Tried on the RG DS: 8 loads (White 2 title screen, Black 2 in battle), with and without reopening the menu
after 0.5 / 1.5 / 3 s, and 3 with the Plus's free memory and the file cache dropped. **None stalled.**

Open leads: the Plus's 1 GB with a 512 MB ROM (the stalls look like waiting on the card), and the menu's
load/undo path (`src/menu.c` `do_load`, `src/resume.c` `menu_jobs`) with the clock-gap hook. Ask the user for:
the flight recorder on during a freeze, the `superdrastic` logs right after it, and whether waiting about 40 s
brings the game back.

## Other things in the user's logs

- The Russian-patched New Super Mario Bros ROM segfaults DraStic (exit 139) 3 times. This is a separate issue.
- The exFAT data partition is marked not cleanly unmounted (hard power-offs).
- The device clock jumped about 10 days ahead (the last boot is dated 2026-11-13).
- `aw88166 … device start failed. retry = 0` on every stream start is normal: a healthy Plus logs it too.
  The user's unit reached `retry = 4` on both amps during one "safer way" suspend retry.
- `suspend failed (Connection timed out): trying the safer way` appears often in `sleep.log`.

## The test kit (left on the RG DS in `/data/w2test`)

Everything ran over ssh, under the device lock:

- `k.py <event> <code> [ms]`: a key press (`event7` pad: A 305, B 304, d-pad 544-547; `event3` HOME = 309).
- `tapb.py X Y`: a tap on the RG DS bottom panel (Goodix `fe5e0000`, 640×480 panel pixels; BananaDS logs
  `[touch] down at X,Y on the panel -> x,y on the DS`). B2W2 battle: POKéMON 500,380; party 440,90 / 180,190 /
  440,190 / 180,290 / 440,290; SHIFT 310,210; RUN 310,406.
- `grab.py` (DRM scanout screenshots).
- `isbattle.py`: exit 0 when the bottom panel shows the battle menu (red top half).
- `restart.sh "KEY=off ..."`: quit BananaDS, write `/data/banana/bananads.env` with those `BANANADS_JIT_` keys,
  launch Black 2 and walk into the grass on Route 6.
- `soak4.sh N`: N counted battles (walk, battle seen, 2 switches, run). It stops at the first
  `data abort` (debug and DTCM-patched builds). `soak3.sh` stops at `non executable` instead (the shipped
  binary).
- `hog.py 2200`: holds 2.2 GB, so the RG DS has the Plus's free memory.
- `abort-debug.log`: the debug build's abort lines above.

Also on the card for this: `roms/nds/Pokemon Black 2.nds` and `Pokemon White 2.nds`, the Black 2 save, BananaDS
states `Pokemon Black 2.1/.9.mst` (`.9` is frozen), and DraStic states for both. Remove them when done.

Traps hit:

- `/run/banana/launch` only finds a game the library has scanned. The rescan happens only on HOME (press B in
  the game list).
- A blind key sequence after a launch that didn't start lands in the menu and starts something else.
- B2W2: the first d-pad presses are lost while the map loads. "Down" on the title menu picks NEW GAME when the
  timing is off (quit without saving). The battle menu remembers its cursor, so d-pad sequences pick RUN (use
  taps). A won battle waits on an A press.
- md5 differences between screenshots are not battles: count battles with the detector.
- `pidof sh` plus a grep on the command line kills your own ssh shell.
