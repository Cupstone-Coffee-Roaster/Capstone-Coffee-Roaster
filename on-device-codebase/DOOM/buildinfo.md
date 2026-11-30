Just a quick guide on how to rebuld DOOM on the roaster.
*This easter egg was built for fun, and uses the doomgeneric library on github. All credit goes to the creator of that project, I'm pretty sure its what everyone uses to port DOOM to everything.*

[https://github.com/ozkl/doomgeneric](https://github.com/ozkl/doomgeneric)

How to rebuild on pi with changes:

```
src=doomgeneric-e257a09527062bfb986b6e5e0780839b6cbd5b71/doomgeneric
cp doom_tft.c "$src/doomgeneric_xlib.c" &&
make -B -C "$src" -j2 CC=gcc LIBS=-lm OUTPUT=doom-tft \
  LDFLAGS=-Wl,--wrap=G_BuildTiccmd \
  CFLAGS="-O2 -DNORMALUNIX -DLINUX -DSNDSERV -D_DEFAULT_SOURCE -DDOOMGENERIC_RESX=320 -DDOOMGENERIC_RESY=200" &&
cp "$src/doom-tft" ./doom-tft &&
nm -S --radix=d ./doom-tft | grep -E ' [bB] frame(\.|$)'
```

run this command block from the DOOM subdirectory (the directory this file is in!) on the pi. This recompiles doomgeneric after making changes to the code.

*Disclosure: AI was used to help make DOOM run on this capstone project. If you don't like the fun and whimsy of DOOM running on a capstone project, then don't launch DOOM. You have been warned.*