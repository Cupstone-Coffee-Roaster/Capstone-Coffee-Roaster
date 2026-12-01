#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

#include "doomgeneric.h"
#include "doomstat.h"
#include "g_game.h"
#include "i_video.h"

#define TFT_WIDTH 240
#define TFT_HEIGHT 180

_Static_assert(DOOMGENERIC_RESX == SCREENWIDTH && DOOMGENERIC_RESY == SCREENHEIGHT,
               "Build DoomGeneric with DOOMGENERIC_RESX=320 and DOOMGENERIC_RESY=200");

static FILE *frames;
static int firing;
static struct timespec start;

void DG_Init(void)
{
    clock_gettime(CLOCK_MONOTONIC, &start);
}

void DG_DrawFrame(void)
{
    static unsigned char frame[TFT_WIDTH * TFT_HEIGHT * 2];
    size_t offset = 0;

    for (int y = 0; y < TFT_HEIGHT; ++y) {
        for (int x = 0; x < TFT_WIDTH; ++x) {
            // Scale to 4:3 and rotate 180 degrees for the mounted panel.
            int source_x = (TFT_WIDTH - 1 - x) * SCREENWIDTH / TFT_WIDTH;
            int source_y = (TFT_HEIGHT - 1 - y) * SCREENHEIGHT / TFT_HEIGHT;
            uint32_t rgb = DG_ScreenBuffer[source_y * SCREENWIDTH + source_x];

            // Convert to RGB565 and send the high byte first.
            uint16_t pixel = ((rgb >> 8) & 0xf800)
                           | ((rgb >> 5) & 0x07e0)
                           | ((rgb >> 3) & 0x001f);
            frame[offset++] = pixel >> 8;
            frame[offset++] = pixel;
        }
    }

    if (fwrite(frame, 1, sizeof(frame), frames) != sizeof(frame) || fflush(frames))
        exit(1);
}

void DG_SleepMs(uint32_t ms)
{
    struct timespec delay = {ms / 1000, (ms % 1000) * 1000000L};
    while (nanosleep(&delay, &delay) < 0 && errno == EINTR) {}
}

uint32_t DG_GetTicksMs(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return ((int64_t)(now.tv_sec - start.tv_sec) * 1000000000
            + now.tv_nsec - start.tv_nsec) / 1000000;
}

int DG_GetKey(int *pressed, unsigned char *key)
{
    (void)pressed;
    (void)key;
    return 0;
}

void DG_SetWindowTitle(const char *title)
{
    (void)title;
}

void __real_G_BuildTiccmd(ticcmd_t *cmd, int maketic);

void __wrap_G_BuildTiccmd(ticcmd_t *cmd, int maketic)
{
    char input = 0;
    if (read(STDIN_FILENO, &input, 1) == 0)
        exit(0);
    if (input == 'F' || input == 'f')
        firing = input == 'F';

    __real_G_BuildTiccmd(cmd, maketic);
    if (gamestate == GS_LEVEL && !paused) {
        cmd->forwardmove = 25;  // Doom's normal walking speed.
        if (input == 'L')
            cmd->angleturn = 1456;  // About eight degrees per click.
        if (input == 'R')
            cmd->angleturn = -1456;
    }
    if (firing)
        cmd->buttons |= BT_ATTACK;
    if (input == 'U')
        cmd->buttons |= BT_USE;
}

int main(int argc, char **argv)
{
    // Keep engine logging out of the binary frame stream.
    int frame_fd = dup(STDOUT_FILENO);
    if (frame_fd < 0)
        return 1;
    frames = fdopen(frame_fd, "wb");
    if (!frames || dup2(STDERR_FILENO, STDOUT_FILENO) < 0 ||
        fcntl(STDIN_FILENO, F_SETFL, O_NONBLOCK) < 0)
        return 1;

    doomgeneric_Create(argc, argv);
    for (;;)
        doomgeneric_Tick();
}
