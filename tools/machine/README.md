# Machine recipe

One recipe for every Mac that runs AI work, so Claude, Codex, Gemini and Factory find the same tools on Allison M4 and Ember M2. This is the first piece of Operation Frictionless Phase 4 (configuration foundation).

## Files

- `Brewfile.common` is installed on every Mac.
- `Brewfile.m2` adds the extra tools Ember M2 uses as the always-on host.
- `check.sh` reports whether a Mac matches, and exits 0 only when it does. It never installs anything.

## Check a Mac

```
tools/machine/check.sh m4
tools/machine/check.sh m2
```

## Bring a Mac up to the recipe

```
brew bundle --file=tools/machine/Brewfile.common
brew bundle --file=tools/machine/Brewfile.m2   # Ember M2 only
tools/machine/check.sh m2
```

Agent command lines not managed by Homebrew stay on their vendors' own installers. Claude Code and Factory Droid use their native installers, and Codex installs with `npm install -g @openai/codex`.

## Changing the recipe

Add a tool here first, then install it, so both Macs stay the same. Owner is the HQ Chief AI Officer.
