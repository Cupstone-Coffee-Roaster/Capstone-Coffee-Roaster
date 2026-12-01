Just a quick guide on how to rebuld DOOM on the roaster.
*This easter egg was built for fun, and uses the doomgeneric library on github. All credit goes to the creator of that project, I'm pretty sure its what everyone uses to port DOOM to everything.*

[https://github.com/ozkl/doomgeneric](https://github.com/ozkl/doomgeneric)

Controls: turn the knob to turn, press Back to fire, press the rotary button to
open doors or use switches, and hold Back for three seconds to quit.

The Use command requires rebuilding the C engine after updating these files.
Run the commands below from this DOOM directory on the Pi.

If you removed the source folder, or it is missing its Makefile, restore it first:

```bash
curl -fL \
  https://codeload.github.com/ozkl/doomgeneric/tar.gz/e257a09527062bfb986b6e5e0780839b6cbd5b71 \
  -o /tmp/cupstone-doom-source.tar.gz &&
tar -xzf /tmp/cupstone-doom-source.tar.gz
```

How to rebuild on pi with changes:

```
src=doomgeneric-e257a09527062bfb986b6e5e0780839b6cbd5b71/doomgeneric
cp doom_tft.c "$src/doomgeneric_xlib.c" &&
make -B -C "$src" -j2 CC=gcc LIBS=-lm OUTPUT=doom-tft \
  LDFLAGS=-Wl,--wrap=G_BuildTiccmd \
  CFLAGS="-O2 -DNORMALUNIX -DLINUX -DSNDSERV -D_DEFAULT_SOURCE -DDOOMGENERIC_RESX=320 -DDOOMGENERIC_RESY=200" &&
install -m 755 "$src/doom-tft" ./doom-tft
```

Restart app.py after installing the new executable. Launch DOOM only through the
five-Back shortcut on the main menu.

*Disclosure: AI was used to help make DOOM run on this capstone project. If you don't like the fun and whimsy of DOOM running on a capstone project, then don't launch DOOM. You have been warned.*
