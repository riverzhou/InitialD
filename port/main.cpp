/*
 * ps3recomp game project -- entry point template.
 *
 * This is the runner. It boots a lifted title through the toolkit's PPU
 * scaffold: allocate the flat guest VM, load the PPU ELF named on the command
 * line, register the lifted function table and the HLE NID handlers, start a
 * frame clock, and dispatch the entry OPD.
 *
 * The scaffold does the work; nothing below reimplements it. ppu_load_elf,
 * ppu_recomp_register, ppu_hle_init, ppu_sysprx_register, ppu_fs_register,
 * lv2_init_syscalls and ppu_run all come from the toolkit, compiled into this
 * project from PS3RECOMP_DIR (see CMakeLists.txt). What is left here is the
 * part a port owns: which backend to present through, how the frame clock is
 * paced, and whatever diagnostics the title turns out to need.
 *
 * runtime/ppu/tests/boot_main.cpp in the toolkit is the same boot in its
 * fully-instrumented form -- crash filter, hang watchdog, guest-PC sampling
 * profiler. Read it when a boot goes wrong; copy from it what the title
 * needs. It is deliberately not what a fresh project starts with.
 *
 * The one part that IS duplicated from it is the frame clock below, because a
 * port is expected to change its pacing and a shared one would be the wrong
 * shape for that. It was copied faithfully, comments and all. If a pacing bug
 * is fixed in one of the two, look at the other.
 *
 * This builds on Windows, macOS and Linux. CI builds and runs it against the
 * boot smoke title on the last two, and compile-checks it against clang-cl on
 * the first (tools/check_ppu_scaffold.py).
 */

/* The lifter's generated header, which declares ppu_context and the function
 * table. It comes first: everything below is written against that struct. */
#include "ppu_recomp.h"

/* The Win32 names -- Sleep, GetTickCount64, CreateThread, InterlockedIncrement,
 * VirtualAlloc, the scalar typedefs -- from one place. On Windows this is a
 * passthrough to <windows.h>; off Windows the toolkit's shim supplies the same
 * names over pthreads and mmap, so the call sites below are written once. */
#include "win32_compat.h"

#include "port_extension.h"   /* optional build extensions (PORT_EXTENSIONS) */

#include <atomic>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef _WIN32
#include "guest_arena.h"   /* the 4 GB aligned guest arena, see alloc_guest_vm */
#endif

#if defined(__APPLE__)
#include <CoreFoundation/CoreFoundation.h>   /* the main thread's run loop, see run_guest */
#include <pthread.h>
#endif

#ifdef _WIN32
/* timeBeginPeriod: <windows.h> arrives with WIN32_LEAN_AND_MEAN set, which
 * excludes the multimedia timer API, so it is asked for by name -- and after
 * windows.h, since timeapi.h uses UINT. No shim exists off Windows because
 * there is nothing to shim: the 15.6 ms default timer granularity this works
 * around is a Windows problem. */
#include <timeapi.h>

extern unsigned g_id_input_obj;   /* defined in ps3recomp/runtime/ppu/ppu_loader.cpp */
#endif

/* ---------------------------------------------------------------------------
 * What the scaffold gives this file
 * -----------------------------------------------------------------------*/
extern "C" {
uint32_t ppu_load_elf(const char* path);      /* ELF -> guest RAM, returns entry OPD */
void     ppu_recomp_register(void);           /* generated: lifted table -> address map */
void     ppu_hle_init(void);                  /* firmware import NID -> HLE handler */
void     ppu_sysprx_register(void);           /* boot-critical CRT (sys_initialize_tls, ...) */
void     ppu_fs_register(void);               /* cellFs over the real game directory */
void     lv2_init_syscalls(void);             /* the lv2 syscall table */
int      ppu_run(uint32_t entry_opd, uint32_t stack_top);

/* This project's own: load whatever real system PRX modules the title needs
 * into guest RAM and register their exports. stubs.cpp has the empty version
 * a game with no lifted PRX wants. */
void     ps3_load_prx_modules(void);

extern const char* ppu_vfs_root;              /* host dir the PS3 mount points map into */
void     ps3_host_quit(const char* why);      /* cellSysutil.c: REQUEST_EXITGAME, then exit 0 */

/* sys_ppu_thread.c: the main thread's stack, as sys_ppu_thread_get_stack_information
 * reports it. Left at 0 it names VM_STACK_BASE, the first created thread's stack. */
extern uint32_t g_ppu_main_stack_addr;
extern uint32_t g_ppu_main_stack_size;

/* The status the guest handed to sys_process_exit. A title that exits that way
 * never returns through ppu_run, so this is only read on the path where the
 * entry function unwound instead. */
extern int     g_sys_process_exit_called;
extern int32_t g_sys_process_exit_code;

/* Host-provided symbols the runtime and the HLE libraries link against. */
uint8_t* vm_base = nullptr;
extern uint32_t ppu_vm_size;                  /* ppu_loader.cpp: the OOB guard */

/* Guest-callback dispatch. g_ps3_guest_caller is the hook the HLE runtime
 * calls back into recompiled code through -- cellSysutil events and the GCM
 * vblank/flip handlers. ppu_guest_call does the OPD -> dispatch. */
typedef void (*ps3_guest_caller_fn)(uint32_t, uint64_t, uint64_t, uint64_t, uint64_t,
                                    uint64_t, uint64_t, uint64_t, uint64_t);
extern ps3_guest_caller_fn g_ps3_guest_caller;
uint64_t ppu_guest_call(uint32_t, uint64_t, uint64_t, uint64_t, uint64_t,
                        uint64_t, uint64_t, uint64_t, uint64_t);

/* The GCM half of the frame clock. */
void     cellGcmTickVBlank(void);
void     cellGcmTickFlip(void);
int      cellGcm_take_flip_pending(void);
void     cellGcm_rsx_process_fifo(void);      /* drain get -> put */
void     cellGcm_fifo_kick_wait(unsigned ms); /* idle wait, woken by a kick */
unsigned cellGcm_flip_request_count(void);
}

/* ---------------------------------------------------------------------------
 * RSX present backend
 * -----------------------------------------------------------------------*/
/* D3D12 on Windows, Metal on Apple, and the null backend's headless software
 * path anywhere else -- the same selection runtime/host/host_posix.c and the
 * toolkit's boot harness make. All three expose the same three entry points,
 * so the frame clock below is backend-agnostic. */
#if defined(_WIN32)
/* 诊断用：把本帧被绘制过的离屏 RT 直接拷到 backbuffer。
 * 本作不用 cellGcmSetDisplayBuffer，最终合成走 RSX 2D 引擎，guest 内存里是空的，
 * 所以常规呈现只能看到 clear 色。见 docs/FINDINGS.md。 */
extern "C" void rsx_d3d12_composite_from_offscreen(uint32_t raw_off);
/* cellGcmSys 的两个入口：移植方替游戏注册显示缓冲用（见 ID_DISPLAY）。 */
extern "C" int  cellGcmSetDisplayBuffer(uint32_t bufferId, uint32_t offset,
                                        uint32_t pitch, uint32_t width, uint32_t height);
extern "C" void cellGcm_replay_display_buffers_to_engine(void);
extern "C" int  rsx_d3d12_backend_init(uint32_t w, uint32_t h, const char* title);
extern "C" void rsx_d3d12_backend_present(void);
extern "C" int  rsx_d3d12_backend_pump_messages(void);
#  define rsx_backend_init    rsx_d3d12_backend_init
#  define rsx_backend_present rsx_d3d12_backend_present
#  define rsx_backend_pump    rsx_d3d12_backend_pump_messages
#  define RSX_BACKEND_NAME    "D3D12"
#elif defined(__APPLE__)
extern "C" int  rsx_metal_backend_init(uint32_t w, uint32_t h, const char* title);
extern "C" void rsx_metal_backend_present(void);
extern "C" int  rsx_metal_backend_pump_messages(void);
#  define rsx_backend_init    rsx_metal_backend_init
#  define rsx_backend_present rsx_metal_backend_present
#  define rsx_backend_pump    rsx_metal_backend_pump_messages
#  define RSX_BACKEND_NAME    "Metal"
#elif defined(PS3RECOMP_RSX_VULKAN)
extern "C" int  rsx_vulkan_backend_init(uint32_t w, uint32_t h, const char* title);
extern "C" void rsx_vulkan_backend_present(void);
extern "C" int  rsx_vulkan_backend_pump_messages(void);
#  define rsx_backend_init    rsx_vulkan_backend_init
#  define rsx_backend_present rsx_vulkan_backend_present
#  define rsx_backend_pump    rsx_vulkan_backend_pump_messages
#  define RSX_BACKEND_NAME    "Vulkan"
#else
extern "C" int  rsx_null_backend_init(uint32_t w, uint32_t h, const char* title);
extern "C" void rsx_null_backend_present(void);
extern "C" int  rsx_null_backend_pump_messages(void);
#  define rsx_backend_init    rsx_null_backend_init
#  define rsx_backend_present rsx_null_backend_present
#  define rsx_backend_pump    rsx_null_backend_pump_messages
#  define RSX_BACKEND_NAME    "null (headless software)"
#endif

/* ---------------------------------------------------------------------------
 * Configuration
 * -----------------------------------------------------------------------*/
/* The flat VM must span every region the PS3 memory map uses, not just the
 * game image: sys_ppu_thread_create puts thread stacks at 0xD0000000, so a
 * smaller arena makes every spawned thread's stack access out of bounds. */
#define VM_SIZE       0x100010000ull   /* the full 32-bit guest space + a 64K guard */
#define STACK_TOP     0x0FF00000u      /* main-thread stack, below the 0x10000000 segment */
#define STACK_SIZE    0x00100000u      /* what the main thread is told it has */
#define WINDOW_WIDTH  1280
#define WINDOW_HEIGHT 720

/* ---------------------------------------------------------------------------
 * Frame clock
 * -----------------------------------------------------------------------*/
/* On real hardware the RSX raises a vblank interrupt about 60 times a second
 * and that is what drives the game's frame loop. With no RSX it is synthesized
 * here: a host thread calls cellGcmTickVBlank/TickFlip, which invoke the
 * handlers the guest registered, and drains the GCM FIFO. Without this the
 * title initialises, registers its handlers and then waits forever.
 *
 * The ticks are driven off real elapsed time rather than off how long present()
 * took. A hidden or occluded window makes present block hard, and pacing the
 * ticks behind it paces the whole game behind it. */
static volatile LONG g_frames_presented = 0;

/* Frames handed to the backend at a guest FLIP boundary -- one per frame the
 * guest actually finished. The presents made before the guest's first flip, so
 * a fresh window is not left blank through a long boot, carry no guest frame
 * and are deliberately not counted. */
extern "C" unsigned ppu_boot_frames_presented(void)
{
    return (unsigned)g_frames_presented;
}

/* ID_LIVE_DRAW=1: 用 toolkit 里那套 live draw 渲染器接管画面。
 *
 * 它和默认的 D3D12 后端二选一：live draw 自己开 D3D12 交换链，所以窗口交给
 * null 后端创建（GDI present 被压掉）。选它的理由只有一个，但足够：
 * RSX 2D 引擎的 blit 只有在这套渲染器下才会在 GPU 侧镜像执行
 * （cellGcmSys.c 的 nv3089 处理），否则就是一次 CPU 拷贝 guest 内存 ——
 * 而本作的画面正是 2D 引擎拼出来的。 */
extern "C" int   rsx_null_backend_init(uint32_t w, uint32_t h, const char* title);
extern "C" void  rsx_null_backend_suppress_present(int on);
extern "C" void* rsx_null_backend_get_hwnd(void);
extern "C" int   rsx_live_draw_init(void* hwnd, uint32_t w, uint32_t h,
                                    const uint8_t* (*guest_ptr)(void*, uint32_t, uint32_t, uint32_t),
                                    void* user);
extern "C" void  rsx_live_draw_present(uint32_t buffer_id);
extern "C" uint32_t cellGcmResolveLocated(int local, uint32_t offset);
extern "C" uint32_t cellGcmResolveIO(uint32_t offset);
extern "C" void  rsx_d3d12_backend_present(void);
extern "C" uint32_t cellGcmGetCurrentDisplayBufferId(void);
extern "C" int  rsx_null_backend_pump_messages(void);

static int s_live_draw = 0;

static const uint8_t* id_live_guest_ptr(void* user, uint32_t location,
                                        uint32_t offset, uint32_t min_bytes)
{
    (void)user;
    if (!vm_base) return NULL;
    uint32_t ea;
    if (location == 0) {
        ea = cellGcmResolveLocated(1, offset);          /* RSX 本机显存 */
    } else {
        ea = cellGcmResolveIO(offset);                  /* 主存，经 IO 表 */
        if (!ea) ea = cellGcmResolveLocated(0, offset);
    }
    if (!ea || ea == 0xFFFFFFFFu ||
        (uint64_t)ea + min_bytes > 0x100000000ull) return NULL;
    return (const uint8_t*)vm_base + ea;
}

static void present_guest_frame(void)
{
    if (s_live_draw)
        rsx_live_draw_present(cellGcmGetCurrentDisplayBufferId());
    else
        rsx_backend_present();
    /* This thread increments and guest threads read, so interlocked rather
     * than a volatile ++, which on arm64 is neither atomic nor a fence. */
    InterlockedIncrement(&g_frames_presented);
}

/* ID_DUMP_VRAM=<off>,<w>,<h>,<pitch>,<file.ppm>
 * 把 RSX 本机内存(guest 0xC0000000+off)的一块区域落盘，用来回答"像素到底停在哪"。
 * 程序启动 6 秒后只写一次；guest 像素是 BGR，直接写成 P6。 */
extern "C" unsigned char* vm_base;
static void id_dump_vram(void)
{
    static int done = 0;
    if (done) return;
    const char* e = getenv("ID_DUMP_VRAM");
    if (!e) return;
    static unsigned long long t0 = 0;
    unsigned long long now = GetTickCount64();
    if (!t0) { t0 = now; return; }
    { static long ms = -1;
      if (ms < 0) { const char* m = getenv("ID_DUMP_VRAM_MS"); ms = m ? atol(m) : 6000; }
      if (now - t0 < (unsigned long long)ms) return; }
    char offs[32] = {0}; unsigned w = 0, h = 0, pitch = 0; char path[260] = {0};
    if (sscanf(e, "%31[^,],%u,%u,%u,%259s", offs, &w, &h, &pitch, path) != 5) return;
    long off = strtol(offs, NULL, 0);
    if (!w || !h || !pitch) return;
    done = 1;
    /* vm_base==0 表示 native-VA 映射，guest 地址就是宿主地址。 */
    const unsigned long long ga = 0xC0000000ull + (unsigned long long)off;
    const unsigned char* src = vm_base ? (vm_base + ga)
                                       : (const unsigned char*)(uintptr_t)ga;
    FILE* f = fopen(path, "wb");
    if (!f) { fprintf(stderr, "[ID] cannot open %s%c", path, 10); return; }
    fprintf(f, "P6%c%u %u%c255%c", 10, w, h, 10, 10);
    for (unsigned y = 0; y < h; y++) {
        const unsigned char* row = src + (size_t)y * pitch;
        for (unsigned x = 0; x < w; x++) {
            unsigned char px[3] = { row[x * 4 + 2], row[x * 4 + 1], row[x * 4 + 0] };
            fwrite(px, 1, 3, f);
        }
    }
    fclose(f);
    fprintf(stderr, "[ID] dumped VRAM off=0x%lX %ux%u pitch=%u -> %s%c",
            off, w, h, pitch, path, 10);
}

static DWORD WINAPI frame_clock(LPVOID)
{
    /* ---------------------------------------------------------------------
     * SE/ADX2 fix (2026-12): CRI's SE driver (sub_374140) reads data1 from the
     * event queue its CriSr SPU is bound to, and the real audio addresses
     * arrive in the SPURS PORT message's data3.  The runtime additionally has
     * two "notification" injections that push {source = spu_id<<32 | 1,
     * data1 = <mailbox value or stop code>} onto that SAME queue, so the driver
     * consumed a data1 of 0 (or 0x110) instead of the address and reported
     * "Address of sound data from SPU is 0" (E08080900) -- and every SE,
     * engine sound included, stayed silent.
     *
     * Measured on this title: baseline 3 errors, mbox-injection off 1,
     * both off 0.  With both off, menu SE and engine sound are audible.
     *
     * Those injections exist for other titles, so they stay in the runtime and
     * are only disabled here, per game, in the port layer.  An explicit
     * environment setting still wins, so this can be re-enabled for bisection.
     * --------------------------------------------------------------------- */
    { const char* e;
      e = getenv("SPU_MBOX_EVENT"); if (!e || !*e) _putenv_s("SPU_MBOX_EVENT", "0");
      e = getenv("SPU_STOP_EVENT"); if (!e || !*e) _putenv_s("SPU_STOP_EVENT", "0");
      /* Depth/colour surfaces are sampled through a GET right after a PUT in this
       * title's 2D blit path; without the context put/get sync the blit reads a
       * stale snapshot (visible as flicker in menus). Same reason the launcher
       * always set it -- moved here so it cannot be lost by how the game is
       * started. */
      e = getenv("GCM_CTX_PUTGET"); if (!e || !*e) _putenv_s("GCM_CTX_PUTGET", "1");
    }

    const char* title = getenv("PS3_TITLE");
    if (!title || !*title) title = "ps3recomp";

    int rsx_ok = 0;
    { const char* ld = getenv("ID_LIVE_DRAW");
      if (ld && *ld && ld[0] != '0') {
          /* live draw 只在 RSX_LIVE_DRAW 说自己启用时才认账。 */
          _putenv_s("RSX_LIVE_DRAW", "1");
          rsx_ok = (rsx_null_backend_init(WINDOW_WIDTH, WINDOW_HEIGHT, title) == 0);
          if (rsx_ok && rsx_live_draw_init(rsx_null_backend_get_hwnd(),
                                           WINDOW_WIDTH, WINDOW_HEIGHT,
                                           id_live_guest_ptr, NULL) == 0) {
              s_live_draw = 1;
              rsx_null_backend_suppress_present(1);
              fprintf(stderr, "[rsx] live-draw up (D3D12); GDI present suppressed%c", 10);
          } else {
              fprintf(stderr, "[rsx] live-draw init FAILED%c", 10);
              rsx_ok = 0;
          }
      } else {
          rsx_ok = (rsx_backend_init(WINDOW_WIDTH, WINDOW_HEIGHT, title) == 0);
      } }
    fprintf(stderr, "[rsx] %s backend init %s\n",
            s_live_draw ? "live-draw" : RSX_BACKEND_NAME,
            rsx_ok ? "OK -- window open" : "FAILED");

    /* ID_DISPLAY=<offset>,<pitch>,<width>,<height>
     *
     * 本作从不调用 cellGcmSetDisplayBuffer：它用 cellGcmSetTile + cellResc 自己
     * 管显示。运行时因此认为"没有任何屏幕目标"（cellGcm_offset_is_display 全假、
     * cellGcm_display_buffer_count()==0），后果有两个：
     *   1. 画到该 surface 的 draw 被当成离屏 pass，永远不进 backbuffer；
     *   2. cellRescSetConvertAndFlip 因为没有 display buffer 而空转，present 从不发生。
     * 由移植方按 RESC 的语义替它注册，两个症状一起消失。见 docs/FINDINGS.md。 */
    { const char* e = getenv("ID_DISPLAY");
      if (e && *e) {
          unsigned off = 0, pitch = 0, w = 0, h = 0;
          if (sscanf(e, "%i,%u,%u,%u", &off, &pitch, &w, &h) == 4 && pitch && w && h) {
              cellGcmSetDisplayBuffer(0, off, pitch, w, h);
              cellGcm_replay_display_buffers_to_engine();
              fprintf(stderr, "[ID] display buffer 0 = off 0x%X %ux%u pitch %u%c",
                      off, w, h, pitch, 10);
          } else {
              fprintf(stderr, "[ID] ID_DISPLAY parse failed: %s%c", e, 10);
          }
      } }

    unsigned  last_flip = 0;
    ULONGLONG next_tick = GetTickCount64();

    for (;;) {
        /* Wait on the FIFO kick event, not a flat Sleep(4): the runtime
         * signals it when the guest needs the walker now (a dry fence queue,
         * a ring recycle, and, opted in, an SPU write of put). Nothing kicks:
         * the same 4 ms. GCM_FIFO_KICK=0 restores the plain sleep. */
        cellGcm_fifo_kick_wait(4);
        ULONGLONG now = GetTickCount64();

        int fired = 0;
        while ((long long)(now - next_tick) >= 0 && fired < 240) {
            cellGcmTickVBlank();
            cellGcmTickFlip();
            /* ID_COMPOSITE_RT=2：每次呈现前声明"合成本帧最后绘制的离屏 RT"。
             * 0=关（默认），与上游 rsx_d3d12_composite_from_offscreen 的约定一致。 */
            { static int s_crt = -1;
              if (s_crt < 0) { const char* e = getenv("ID_COMPOSITE_RT");
                               s_crt = e ? atoi(e) : 0; }
              if (s_crt) rsx_d3d12_composite_from_offscreen((uint32_t)s_crt); }
            /* Present a pending flip BEFORE draining any further. The flip
             * fires at a get==put frame boundary on the guest thread, so the
             * batch held right now is exactly the completed frame; presenting
             * after the drain races the guest's next-frame writes and shows a
             * mixed one. */
            if (rsx_ok && cellGcm_take_flip_pending()) {
                /* Drain FIRST. The frame the flip names is whatever the guest
                 * had queued when it asked for it, and with RESC_FLIP_WAIT the
                 * guest then blocks until this present finishes, so the queue
                 * cannot grow while the copy is recorded. Presenting before the
                 * drain (the old order) could copy the surface with this
                 * frame's tail -- the UI 2D blit -- still unexecuted, which is
                 * the one-frame "text window vanished" flicker
                 * (docs/FINDINGS.md round 181). */
                cellGcm_rsx_process_fifo();
                present_guest_frame();
                last_flip = cellGcm_flip_request_count();
            }
            /* Drain the FIFO every tick. This is what writes the RSX sync-fence
             * labels the game's per-frame logic blocks on, so it has to keep
             * advancing at 60 Hz even while present() throttles. */
            if (rsx_ok) cellGcm_rsx_process_fifo();
            next_tick += 16;             /* ~60 Hz */
            fired++;
        }
        if (fired >= 240) next_tick = now;   /* fell too far behind -- resync */
        if (auto poll = port_extension()->frame_poll) poll();
        id_dump_vram();

        /* Drain at the outer cadence too, not only on the 16 ms tick: titles
         * fence every render pass on a label the drain writes, and one wave of
         * those at 16 ms apiece paces the guest into single-figure frame rates.
         * The real RSX writes them in microseconds. */
        if (rsx_ok) {
            if (cellGcm_take_flip_pending()) {
                cellGcm_rsx_process_fifo();
                present_guest_frame();
                last_flip = cellGcm_flip_request_count();
            }
            cellGcm_rsx_process_fifo();

            if ((s_live_draw ? rsx_null_backend_pump_messages() : rsx_backend_pump()) != 0) {
                rsx_ok = 0;              /* window closed */
                /* ...so quit, as the console's Quit Game does, instead of
                 * leaving the game running with no window. */
                ps3_host_quit("window closed");
                continue;
            }
            /* Present on a guest flip. A present on a fixed clock can catch the
             * drain mid-frame and flash a partial one. Before the first flip
             * present freely, so the window is not blank during boot. */
            unsigned fc = cellGcm_flip_request_count();
            if (fc != last_flip) {
                present_guest_frame();
                last_flip = fc;
            } else if (fc == 0) {
                rsx_backend_present();
            }
        }
    }
    return 0;
}

/* ---------------------------------------------------------------------------
 * VFS root
 * -----------------------------------------------------------------------*/
/* Derive the directory holding PS3_GAME from the EBOOT path
 * <root>/PS3_GAME/USRDIR/EBOOT.elf -> <root>. $PS3_VFS_ROOT overrides. */
static char s_vfs_root[1024];

static void derive_vfs_root(const char* eboot)
{
    const char* env = getenv("PS3_VFS_ROOT");
    if (env && *env) { ppu_vfs_root = env; return; }

    strncpy(s_vfs_root, eboot, sizeof s_vfs_root - 1);
    for (char* p = s_vfs_root; *p; p++) if (*p == '\\') *p = '/';
    /* strip EBOOT.elf, USRDIR and PS3_GAME */
    for (int i = 0; i < 3; i++) { char* s = strrchr(s_vfs_root, '/'); if (s) *s = 0; }
    if (!s_vfs_root[0]) strcpy(s_vfs_root, ".");
    ppu_vfs_root = s_vfs_root;
}

/* ---------------------------------------------------------------------------
 * Guest VM
 * -----------------------------------------------------------------------*/
#ifdef _WIN32
/* Demand-paging for the flat VM: reserve the whole 4 GB guest space, which
 * costs no commit, and commit each 64 KB page on first access. Every 32-bit
 * guest offset is then valid, so a garbage guest pointer reads zero instead of
 * killing the process. Faults outside the arena fall through untouched. */
static LONG WINAPI vm_commit_veh(EXCEPTION_POINTERS* ep)
{
    if (ep->ExceptionRecord->ExceptionCode == EXCEPTION_ACCESS_VIOLATION) {
        ULONG_PTR fault = ep->ExceptionRecord->ExceptionInformation[1];
        uintptr_t base  = (uintptr_t)vm_base;
        if (vm_base && fault >= base && fault < base + VM_SIZE) {
            void* page = (void*)(fault & ~(uintptr_t)0xFFFF);
            if (VirtualAlloc(page, 0x10000, MEM_COMMIT, PAGE_READWRITE))
                return EXCEPTION_CONTINUE_EXECUTION;
        }
    }
    return EXCEPTION_CONTINUE_SEARCH;
}
#endif

static bool alloc_guest_vm(void)
{
#ifdef _WIN32
    AddVectoredExceptionHandler(1, vm_commit_veh);
    vm_base = (uint8_t*)VirtualAlloc(NULL, VM_SIZE, MEM_RESERVE, PAGE_READWRITE);
    ppu_vm_size = 0;              /* the whole space is backed; no OOB guard needed */
#else
    /* No vectored exception handlers off Windows, so the arena is mapped up
     * front and lazily backed by the OS: only pages the title touches cost
     * anything. It spans the whole 32-bit space plus the guard, as on Windows.
     * It used to stop below 0xE0000000, but the raw SPU windows (local store
     * and problem-state registers, runtime/spu/spu_raw.c) live from there up.
     * Every load and store a title made into one was reported as an
     * out-of-bounds access and dropped, so a raw SPU was never loaded or
     * started, and sys_raw_spu_create, which clears the registers through
     * vm_base directly, wrote past the end of the mapping. With the whole
     * space backed, ppu_vm_size 0 also gives the loader's bounds check the
     * one-compare fast path Windows already has.
     *
     * mmap, not calloc: vm_commit() hands vm_base + addr to mprotect, which
     * takes page-aligned addresses only. glibc serves an allocation this big
     * from its own mmap chunk and returns a pointer 16 bytes past the page
     * start, so every commit failed with EINVAL and sys_memory_allocate
     * answered ENOMEM to every call. And 4 GB aligned, not merely page
     * aligned: the HLE recovers guest addresses by truncating host pointers
     * to 32 bits, as vm_init() guarantees for the toolkit's own arena (see
     * guest_arena.h). */
    vm_base = guest_arena_map(VM_SIZE);
    ppu_vm_size = 0;              /* the whole space is backed; no OOB guard needed */
    if (vm_base && ((uintptr_t)vm_base & 0xFFFFFFFFu)) {
        fprintf(stderr, "guest arena at %p is not 4 GB aligned\n", (void*)vm_base);
        guest_arena_unmap(vm_base, VM_SIZE);
        vm_base = nullptr;
    }
#endif
    return vm_base != nullptr;
}

/* ---------------------------------------------------------------------------
 * Main
 * -----------------------------------------------------------------------*/
static void harness_guest_caller(uint32_t opd, uint64_t a0, uint64_t a1,
                                 uint64_t a2, uint64_t a3, uint64_t a4,
                                 uint64_t a5, uint64_t a6, uint64_t a7)
{
    ppu_guest_call(opd, a0, a1, a2, a3, a4, a5, a6, a7);
}

/* ---------------------------------------------------------------------------
 * Running the guest
 * -----------------------------------------------------------------------*/
#if defined(__APPLE__)
/* AppKit only runs on the process's main thread. The Metal backend creates
 * its window and pumps its events with dispatch_sync onto the main queue
 * when it is called from any other thread, as it is from the frame clock.
 * With the guest on the main thread nothing ever serviced that queue: the
 * frame clock blocked in its first rsx_backend_init, no vblank or flip was
 * ever delivered and the FIFO never drained. A title that waits for a flip
 * hangs there. So the guest runs on a thread of its own, with the same
 * 256 MB host stack every guest thread gets (sys_ppu_thread.c), and the
 * main thread turns the run loop until ppu_run returns. Headless runs never
 * touch the main queue, which is why CI does not see the difference. */
struct guest_run { uint32_t entry, stack_top; int rc; volatile int done; };

static void* guest_thread(void* arg)
{
    guest_run* g = (guest_run*)arg;
    g->rc = ppu_run(g->entry, g->stack_top);
    __atomic_store_n(&g->done, 1, __ATOMIC_RELEASE);
    CFRunLoopStop(CFRunLoopGetMain());
    return nullptr;
}

static int run_guest(uint32_t entry, uint32_t stack_top)
{
    /* ID_POKE32="ea=val[,ea=val...]": write 32-bit words once, right before the
     * guest starts.  Diagnostic: it answers "does this field matter?" by
     * putting the value a working run has into the field ours lacks. */
    { const char* e = getenv("ID_POKE32");
      if (e && *e) { extern uint8_t* vm_base;
        const char* p = e;
        while (*p && vm_base) {
            char* end = NULL;
            const unsigned long ea = strtoul(p, &end, 0);
            if (!end || *end != '=') break;
            p = end + 1;
            const unsigned long v = strtoul(p, &end, 0);
            if (ea < 0x14000000ul) {
                *(volatile uint32_t*)(vm_base + ea) = (uint32_t)__builtin_bswap32((uint32_t)v);
                fprintf(stderr, "[poke32] *(0x%08lX) = 0x%08lX%c", ea, v, 10);
            }
            if (!end) break;
            p = end;
            while (*p == ',' || *p == ' ') p++;
        }
        fflush(stderr);
      } }
    static guest_run g;
    g.entry = entry; g.stack_top = stack_top; g.rc = 0; g.done = 0;
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, 256u * 1024u * 1024u);
    pthread_t th;
    int err = pthread_create(&th, &attr, guest_thread, &g);
    pthread_attr_destroy(&attr);
    if (err != 0) {
        fprintf(stderr, "[boot] could not start the guest thread (%d)\n", err);
        return -1;
    }
    /* Short slices: CFRunLoopStop only ends a run that is already going. */
    while (!__atomic_load_n(&g.done, __ATOMIC_ACQUIRE))
        CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.05, false);
    pthread_join(th, nullptr);
    return g.rc;
}
#else
extern "C" void ppu_xhit_arm(void);
extern "C" void ppu_trace_dump(void);
extern "C" void ppu_trace_start(void);

static void poke32_once(void)
{
    /* ID_POKE32="ea=val[,ea=val...]": write 32-bit words once, right before the
     * guest starts.  Diagnostic only: it answers "does this field matter?" by
     * putting the value a working run has into the field ours lacks.  See
     * docs/ENGINE_SOUND.md 79.x for what it was used to test. */
    static int done;
    if (done) return;
    done = 1;
    const char* e = getenv("ID_POKE32");
    extern uint8_t* vm_base;
    fprintf(stderr, "[boot] poke32: env=%s vm_base=%p%c",
            e && *e ? e : "(unset)", (void*)vm_base, 10);
    if (!e || !*e || !vm_base) { fflush(stderr); return; }
    const char* p = e;
    while (*p) {
        char* end = NULL;
        const unsigned long ea = strtoul(p, &end, 0);
        if (!end || *end != '=') break;
        p = end + 1;
        const unsigned long v = strtoul(p, &end, 0);
        if (ea < 0x14000000ul) {
            *(volatile uint32_t*)(vm_base + ea) = (uint32_t)__builtin_bswap32((uint32_t)v);
            fprintf(stderr, "[poke32] *(0x%08lX) = 0x%08lX%c", ea, v, 10);
        }
        if (!end) break;
        p = end;
        while (*p == ',' || *p == ' ') p++;
    }
    fflush(stderr);
}

static int run_guest(uint32_t entry, uint32_t stack_top)
{
    poke32_once();
    ppu_xhit_arm();
    ppu_trace_start();
    const int rc = ppu_run(entry, stack_top);
    ppu_trace_dump();
    return rc;
}
#endif

/* Registered with atexit when an extension has a stop callback; the flag keeps
 * it to one call even if exit is reached twice. */
static void port_extension_stop_once(void)
{
    static std::atomic<bool> stopped{false};
    if (stopped.exchange(true)) return;
    if (auto stop = port_extension()->stop) stop();
}

/* ID_WATCHDOG: see the call site in main(). wd_period is seconds. */
static volatile long wd_period = 0;

extern "C" void ppu_report_guest_lrs(void);
extern "C" const char* g_hle_inflight[64];

static DWORD WINAPI watchdog_thread(void*)
{
    for (;;) {
        /* ID_WATCHDOG_TS=<hex EA>: dump the first 128 bytes of that SPURS
         * taskset context each tick, big-endian. The question this answers is
         * what the guest job system's own state machine looks like while the
         * main thread waits: which task slots are pending/enabled, and which
         * words move between ticks. The LF queue at 0x100D4D00 turned out not
         * to be where the work is delivered (its h1 never advances even though
         * the consumer task does wake and run ~32 ms), so the taskset context is
         * the next place the work has to be visible.
         *
         * GCM_LFQ_WATCH=<hex EA> (same variable the SPURS queue dump uses) is
         * re-read every tick so the two views line up in time. */
        { static const char* ts_env = (const char*)-1;
          if (ts_env == (const char*)-1) ts_env = getenv("ID_WATCHDOG_TS");
          if (ts_env && *ts_env) {
              const unsigned ts = (unsigned)strtoul(ts_env, NULL, 16);
              if (ts) {
                  static const char* q_env = (const char*)-1;
                  if (q_env == (const char*)-1) q_env = getenv("GCM_LFQ_WATCH");
                  const unsigned q = (q_env && *q_env) ? (unsigned)strtoul(q_env, NULL, 16) : 0;
                  fprintf(stderr, "[wd-ts] taskset=0x%08X:", ts);
                  for (unsigned o = 0; o < 128u; o += 4u) {
                      const unsigned char* b = vm_base + ts + o;
                      fprintf(stderr, " %08X",
                              ((unsigned)b[0] << 24) | ((unsigned)b[1] << 16) |
                              ((unsigned)b[2] << 8) | (unsigned)b[3]);
                      if ((o & 15u) == 12u && o + 4u < 128u) fprintf(stderr, "%c[wd-ts]              ", 10);
                  }
                  fprintf(stderr, "%c", 10);
                  if (q) {
                      fprintf(stderr, "[wd-q ] h1=%04X h4=%04X h5=%04X h8=%04X w0C=%08X w30=%08X%c",
                              ((unsigned)vm_base[q+0]<<8)|vm_base[q+1],
                              ((unsigned)vm_base[q+6]<<8)|vm_base[q+7],
                              ((unsigned)vm_base[q+8]<<8)|vm_base[q+9],
                              ((unsigned)vm_base[q+14]<<8)|vm_base[q+15],
                              ((unsigned)vm_base[q+12]<<24)|((unsigned)vm_base[q+13]<<16)|
                              ((unsigned)vm_base[q+14]<<8)|vm_base[q+15],
                              ((unsigned)vm_base[q+0x30]<<24)|((unsigned)vm_base[q+0x31]<<16)|
                              ((unsigned)vm_base[q+0x32]<<8)|vm_base[q+0x33], 10);
                  }
                  fflush(stderr);
              }
          } }
        /* ID_WATCH_EA=<hex EA>: hexdump 96 bytes of guest memory each tick.
         *
         * The SPU/PPU deadlocks in this title live in small shared control
         * blocks (a CRI queue header, a cellSpurs taskset instance) that both
         * sides poll by atomics. Printing the block over time answers the one
         * question a single snapshot cannot: is the value the waiter watches
         * static because nobody writes it, or because our atomic read is
         * stale? */
        { static const char* we = (const char*)-1;
          if (we == (const char*)-1) we = getenv("ID_WATCH_EA");
          if (we && *we) {
              const unsigned ea = (unsigned)strtoul(we, NULL, 16);
              if (vm_base && ea) {
                  const unsigned char* m = vm_base + ea;
                  fprintf(stderr, "[wd-mem] 0x%08X:", ea);
                  for (unsigned o = 0; o < 96u; o += 4u) {
                      fprintf(stderr, " %08X",
                              ((unsigned)m[o] << 24) | ((unsigned)m[o + 1] << 16) |
                              ((unsigned)m[o + 2] << 8) | (unsigned)m[o + 3]);
                  }
                  fprintf(stderr, "%c", 10);
                  fflush(stderr);
              }
          } }
        /* ID_SCAN=<hex value>:<lo>:<hi>[:<step>] -- every tick, list the
         * guest addresses in [lo,hi) whose 32-bit word equals <value>.
         *
         * Finding a derived field without knowing the object: hold a d-pad
         * direction and scan for the mask word the input manager keeps
         * (0x0D50A0 writes the current mask at object+0x138, pressed at +0x130).
         * The addresses that light up while the key is held are the candidates. */
        /* ID_WATCH_INPUT=1: dump 96 bytes of the pad manager (object + 0x120)
         * every tick. The object lives on the heap, so this is the only way to
         * be sure the watched address is still the input state and not a stale
         * one from a previous process layout. */
        /* ID_WATCH_PADGLOB=1: report every change of the TOC global that holds
         * the pad-subsystem container (0x8667B0). The init runs on
         * *(that)+0x9A44 once, and the per-frame poll reads it again -- if the
         * value changes in between, the poll sees an uninitialised container
         * and "controller ready" stays 0 (docs/FINDINGS.md 202). */
        { static int pg = -1; static unsigned last = 0; static unsigned f = 0;
          if (pg < 0) pg = getenv("ID_WATCH_PADGLOB") ? 1 : 0;
          if (pg) {
              auto rd = [](unsigned ea) {
                  const unsigned char* q = (const unsigned char*)vm_base + ea;
                  return ((unsigned)q[0] << 24) | ((unsigned)q[1] << 16) |
                         ((unsigned)q[2] << 8) | (unsigned)q[3];
              };
              /* The object handed to the pad init is *(*0x8667B0) + 0x9A44 --
               * two loads, not one (the lifted call site does
               * lwz r29,-0x38C0(r2); lwz r3,0(r29); addi r3,r3,0x9A44). So the
               * thing that gets swapped is the INNER pointer. */
              const unsigned outer = rd(0x8667B0u);
              const unsigned v = outer ? rd(outer) : 0;
              if (v != last) {
                  fprintf(stderr, "[padglob] outer=0x%08X inner 0x%08X -> 0x%08X "
                          "(obj 0x%08X) at tick=%u%c",
                          outer, last, v, v + 0x9A44u, f, 10);
                  fflush(stderr);
                  last = v;
              }
              f++;
          } }

        { static int wi = -1;
          if (wi < 0) wi = getenv("ID_WATCH_INPUT") ? 1 : 0;
          if (wi && g_id_input_obj) {
              const unsigned ea = g_id_input_obj + 0x120u;
              /* 128 bytes, i.e. up to object+0x19F: the controller-ready gate
               * that decides whether d-pad/stick become direction bits at all
               * lives at +0x191 (see docs/FINDINGS.md 182), 18 bytes past the
               * 96 this used to print. */
              fprintf(stderr, "[inp] ea=0x%08X:", ea);
              for (int i = 0; i < 128; i += 4) {
                  const unsigned char* q = vm_base + ea + i;
                  fprintf(stderr, " %08X",
                          ((unsigned)q[0] << 24) | ((unsigned)q[1] << 16) |
                          ((unsigned)q[2] << 8) | (unsigned)q[3]);
              }
              /* The four numbers that decide the input question, decoded, so a
               * menu-vs-race comparison is a grep and not an offset exercise:
               *   pressed(+0x130) current(+0x138) repeat(+0x140)
               *   stick bytes(+0x144..146) device mask(+0x178) ready(+0x191)
               *   analog-mode(+0x17C)                                             */
              { const unsigned char* b = vm_base + g_id_input_obj;
                auto w32 = [&](unsigned off) {
                    const unsigned char* q = b + off;
                    return ((unsigned)q[0] << 24) | ((unsigned)q[1] << 16) |
                           ((unsigned)q[2] << 8) | (unsigned)q[3];
                };
                /* Is the object the pad manager owns the same one the car and
                 * the name-confirm box read? They go through the accessor at
                 * 0x004DAD04, which reads **(TOC-0x6988) + 0x146.  Dump that
                 * pointer next to ours: if they differ, every direction bit we
                 * watch here is irrelevant to the consumer that matters. */
                auto rd_ea = [](unsigned ea) {
                    const unsigned char* q = vm_base + ea;
                    return ((unsigned)q[0] << 24) | ((unsigned)q[1] << 16) |
                           ((unsigned)q[2] << 8) | (unsigned)q[3];
                };
                const unsigned car_holder = rd_ea(0x8636E8u);
                const unsigned car_obj = car_holder ? rd_ea(car_holder) : 0u;
                fprintf(stderr, "[inp] pressed=%08X cur=%08X rep=%08X dev=%08X "
                        "an0=%02X an1=%02X an2=%02X ready=%02X analog=%02X "
                        "carobj=%08X%c",
                        w32(0x130), w32(0x138), w32(0x140), w32(0x178),
                        (unsigned)b[0x144], (unsigned)b[0x145], (unsigned)b[0x146],
                        (unsigned)b[0x191], (unsigned)b[0x17C], car_obj, 10);
                if (car_obj && car_obj != g_id_input_obj) {
                    const unsigned char* c = vm_base + car_obj;
                    fprintf(stderr, "[inp] CAR pressed=%08X cur=%08X an0=%02X "
                            "an1=%02X an2=%02X%c",
                            ((unsigned)c[0x130] << 24) | ((unsigned)c[0x131] << 16) |
                            ((unsigned)c[0x132] << 8) | (unsigned)c[0x133],
                            ((unsigned)c[0x138] << 24) | ((unsigned)c[0x139] << 16) |
                            ((unsigned)c[0x13A] << 8) | (unsigned)c[0x13B],
                            (unsigned)c[0x144], (unsigned)c[0x145], (unsigned)c[0x146], 10);
                }
                fflush(stderr); }
          } }

        /* ID_FORCE_READY=1: diagnostic only. Sets the two gate bytes the
         * analog path in front of it (manager+0x191 "controller ready" and
         * manager+0x17C "analog mapping on") so the rest of the chain can be
         * observed without first fixing the pad-subsystem registration.
         * This is a probe, not a fix: it writes guest state every tick. */
        { static int fr = -1;
          if (fr < 0) fr = getenv("ID_FORCE_READY") ? 1 : 0;
          if (fr && g_id_input_obj && vm_base) {
              vm_base[g_id_input_obj + 0x191u] = 1;
              vm_base[g_id_input_obj + 0x17Cu] = 1;
          } }

        /* ID_WATCH_PADOBJ=1: the pad subsystem object the "controller ready"
         * gate is computed from (docs/FINDINGS.md 193): TOC-0x38C0 holds a
         * pointer, +0x9A44 into it is an array of four 80-byte device slots,
         * and sub_D3E88() counts the slots that are occupied and whose type is
         * not 17/18. That count is what makes +0x191 non-zero, and +0x191 is
         * the gate in front of the analog stick bytes the car reads. */
        { static int pj = -1;
          if (pj < 0) pj = getenv("ID_WATCH_PADOBJ") ? 1 : 0;
          if (pj) {
              auto rd = [](unsigned ea) {
                  const unsigned char* q = vm_base + ea;
                  return ((unsigned)q[0] << 24) | ((unsigned)q[1] << 16) |
                         ((unsigned)q[2] << 8) | (unsigned)q[3];
              };
              /* The guest's own libpad state: *(TOC-0x11BC) = *(0x868EB4).
               * sub_428470/sub_428710 (the two thunks the pad-subsystem
               * registration loop goes through) both bail out unless
               * state+0x34 == 2, and the loop needs state+0x2C > port.
               * docs/FINDINGS.md 194. */
              /* Two different TOC slots point at "the libpad state": the game's
               * own TOC (0x86A070) uses -0x11BC -> 0x868EB4, but the libpad
               * module runs with its own TOC (0x879F9C), whose -0x11BC is
               * 0x868DE0. Dump BOTH: whichever is non-zero/opened is the one
               * the getter actually tests. */
              { const unsigned st2 = rd(0x868DC0u);
                fprintf(stderr, "[padobj] libpad(alt) st=0x%08X +2C=%08X +34=%08X%c",
                        st2, st2 ? rd(st2 + 0x2C) : 0u, st2 ? rd(st2 + 0x34) : 0u, 10); }
              { const unsigned st = rd(0x868EB4u);
                if (st) {
                    fprintf(stderr, "[padobj] libpad st=0x%08X +20=%08X +2C=%08X "
                            "+34=%08X +38=%08X%c", st, rd(st + 0x20), rd(st + 0x2C),
                            rd(st + 0x34), rd(st + 0x38), 10);
                } }
              /* If the pad subsystem object pointer was still NULL when
               * sub_D4D50() ran, its init wrote to 0x9A44 (pointer 0 + 0x9A44)
               * instead of the real object. Dump both so the two cases are
               * distinguishable at runtime. docs/FINDINGS.md 202. */
              { const unsigned lit = 0x9A44u;
                fprintf(stderr, "[padobj] lowmem 0x%08X: +0=%08X +4=%08X +C=%08X "
                        "+10=%08X +14=%08X +1C=%08X +50=%08X%c",
                        lit, rd(lit), rd(lit + 4), rd(lit + 0xC), rd(lit + 0x10),
                        rd(lit + 0x14), rd(lit + 0x1C), rd(lit + 0x50), 10); }
              /* The object sub_D4D50() was handed at init time (captured with a
               * temporary probe): *(0x8667B0) evaluated to 0xB2D988 then, so the
               * init wrote to 0xB373CC. The poll uses 0x8BF084 later. Dump both
               * so "the init ran on a different object" is visible.
               * docs/FINDINGS.md 202. */
              { const unsigned alt = 0x00B373CCu;
                fprintf(stderr, "[padobj] alt 0x%08X: hdr4=%08X hdrC=%08X "
                        "slot0[+1C]=%08X slot0[+30]=%08X slot1[+1C]=%08X%c",
                        alt, rd(alt + 4), rd(alt + 0xC), rd(alt + 0x1C),
                        rd(alt + 0x30), rd(alt + 0x50 + 0x1C), 10); }
              const unsigned g = rd(0x8667B0u);
              if (g) {
                  const unsigned base = g + 0x9A44u;
                  fprintf(stderr, "[padobj] base=0x%08X hdr:", base);
                  for (int i = 0; i < 8; i++) fprintf(stderr, " %08X", rd(base + i * 4));
                  for (int sl = 0; sl < 4; sl++) {
                      const unsigned o = base + (unsigned)sl * 80u;
                      fprintf(stderr, " | slot%d port=%08X cnt=%d id=%08X type=%08X",
                              sl, rd(o + 4), (int)rd(o + 12), rd(o + 28), rd(o + 48));
                  }
                  fprintf(stderr, "%c", 10);
                  fflush(stderr);
              } } }

        { static const char* se = (const char*)-1;
          if (se == (const char*)-1) se = getenv("ID_SCAN");
          if (se && *se) {
              unsigned val = 0, lo = 0, hi = 0, step = 4;
              if (sscanf(se, "%x:%x:%x:%x", &val, &lo, &hi, &step) >= 3) {
                  unsigned n = 0;
                  fprintf(stderr, "[scan] value=0x%08X in [0x%08X,0x%08X):", val, lo, hi);
                  for (unsigned a = lo; a + 4 <= hi && n < 24; a += (step ? step : 4)) {
                      const unsigned char* q = vm_base + a;
                      const unsigned w = ((unsigned)q[0] << 24) | ((unsigned)q[1] << 16) |
                                         ((unsigned)q[2] << 8) | (unsigned)q[3];
                      if (w == val) { fprintf(stderr, " 0x%08X", a); n++; }
                  }
                  fprintf(stderr, "  (%u hit%s)%c", n, n == 1 ? "" : "s", 10);
                  fflush(stderr);
              }
          } }
        Sleep((DWORD)(wd_period * 1000));
        fprintf(stderr, "[watchdog] ---- guest threads by lr ----%c", 10);        ppu_report_guest_lrs();
        for (unsigned t = 0; t < 64u; t++)
            if (g_hle_inflight[t])
                fprintf(stderr, "[watchdog]   guest-tid %-3u inside %s%c",
                        t, g_hle_inflight[t], 10);
        fflush(stderr);
    }
}

/* ID_BOOTTIME=1: print how long each boot phase took, from process start.
 *
 * "3-5 seconds of black window before anything appears" has several possible
 * owners -- the 190 MB executable's page-in, the ELF load, the 1.3 GB of lifted
 * code being registered, or the guest's own init -- and they are fixed in
 * different places. Measure before choosing one. QPC because GetTickCount64 is
 * millisecond-quantised and several of these phases are shorter than that. */
static unsigned long long boot_us(void)
{
    static LARGE_INTEGER freq = {0}, t0 = {0};
    LARGE_INTEGER n;
    if (!freq.QuadPart) { QueryPerformanceFrequency(&freq); QueryPerformanceCounter(&t0); }
    QueryPerformanceCounter(&n);
    return (unsigned long long)((n.QuadPart - t0.QuadPart) * 1000000ull / freq.QuadPart);
}
static int boot_time_on(void)
{
    static int on = -1;
    if (on < 0) on = getenv("ID_BOOTTIME") ? 1 : 0;
    return on;
}
static void boot_mark(const char* what)
{
    if (boot_time_on()) fprintf(stderr, "[boottime] %6llu.%03llu ms  %s\n",
                                boot_us() / 1000ull, boot_us() % 1000ull, what);
    fflush(stderr);
}


#ifdef _WIN32
#include <tlhelp32.h>

/* ID_PERF_THREADS=1: once a second, print the four host threads that burned the
 * most CPU in the last second, with the name ps3_thread_name() gave them
 * ("ppu main", "spurs pm", "spurs kernel", "spu job", "audio mix", ...).
 *
 * The window title's FPS says the scene is slow but not WHO is slow, and the
 * guest-PC sampler only sees ntdll while threads are parked.  This table is how
 * the race's two saturated, NON-guest threads were identified as SPURS-side
 * threads instead of the guest PPU. */
static DWORD WINAPI perf_threads_thread(LPVOID)
{
    typedef HRESULT (WINAPI *get_desc_fn)(HANDLE, PWSTR*);
    get_desc_fn get_desc = (get_desc_fn)(void*)GetProcAddress(
        GetModuleHandleA("kernel32.dll"), "GetThreadDescription");
    struct Ent { DWORD id; BYTE used; ULONGLONG cpu; char name[56]; };
    static Ent prev[512];
    fprintf(stderr, "[perf] thread sampler up%c", 10);
    for (;;) {
        Sleep(1000);
        HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        if (snap == INVALID_HANDLE_VALUE) continue;
        Ent cur[512];
        int n = 0;
        THREADENTRY32 te; te.dwSize = sizeof te;
        if (Thread32First(snap, &te)) do {
            if (te.th32OwnerProcessID != GetCurrentProcessId()) continue;
            if (n >= (int)(sizeof cur / sizeof cur[0])) break;
            HANDLE h = OpenThread(THREAD_QUERY_LIMITED_INFORMATION, FALSE, te.th32ThreadID);
            if (!h) continue;
            ULONGLONG cpu = 0;
            FILETIME c, e, k, u;
            if (GetThreadTimes(h, &c, &e, &k, &u)) {
                cpu = (((ULONGLONG)k.dwHighDateTime << 32) | k.dwLowDateTime)
                    + (((ULONGLONG)u.dwHighDateTime << 32) | u.dwLowDateTime);
            }
            cur[n].id = te.th32ThreadID;
            cur[n].used = 1;
            cur[n].cpu = cpu;
            cur[n].name[0] = 0;
            if (get_desc) {
                PWSTR d = NULL;
                if (SUCCEEDED(get_desc(h, &d)) && d) {
                    WideCharToMultiByte(CP_UTF8, 0, d, -1, cur[n].name,
                                        sizeof cur[n].name, NULL, NULL);
                    LocalFree(d);
                }
            }
            if (!cur[n].name[0]) {
                /* name-less: fall back to the thread's start address */
                typedef LONG (NTAPI *ntq_fn)(HANDLE, ULONG, PVOID, ULONG, PULONG);
                static ntq_fn ntq;
                if (!ntq) ntq = (ntq_fn)(void*)GetProcAddress(GetModuleHandleA("ntdll.dll"),
                                                              "NtQueryInformationThread");
                void* start = NULL; ULONG got = 0;
                if (ntq && ntq(h, 9 /*ThreadQuerySetWin32StartAddress*/, &start,
                               sizeof start, &got) == 0 && start) {
                    snprintf(cur[n].name, sizeof cur[n].name, "@%p", start);
                } else {
                    snprintf(cur[n].name, sizeof cur[n].name, "?");
                }
            }
            n++;
            CloseHandle(h);
        } while (Thread32Next(snap, &te));
        CloseHandle(snap);
        for (int i = 0; i < n; i++) {
            ULONGLONG p = 0;
            for (int j = 0; j < (int)(sizeof prev / sizeof prev[0]); j++)
                if (prev[j].used && prev[j].id == cur[i].id) { p = prev[j].cpu; break; }
            cur[i].cpu = (cur[i].cpu > p) ? cur[i].cpu - p : 0;
        }
        for (int k = 0; k < 4 && k < n; k++) {
            int best = -1;
            for (int i = 0; i < n; i++)
                if (cur[i].used && (best < 0 || cur[i].cpu > cur[best].cpu)) best = i;
            if (best < 0 || cur[best].cpu == 0) break;
            fprintf(stderr, "[perf] top%d tid=%lu %6.1f%% cpu=%-8llums %s%c", k,
                    (unsigned long)cur[best].id, cur[best].cpu / 10000.0,
                    (unsigned long long)(cur[best].cpu / 10000), cur[best].name, 10);
            cur[best].used = 0;
        }
        memcpy(prev, cur, sizeof prev);
        if (n < (int)(sizeof prev / sizeof prev[0]))
            memset(&prev[n], 0, sizeof prev[0] * ((sizeof prev / sizeof prev[0]) - n));
    }
    return 0;
}
#endif

#ifdef _WIN32
/* ID_WRITE_F32=<hex EA>,<float>: write a 32-bit float to guest memory every
 * 100 ms (the game rewrites its own constants every frame, so a one-shot poke
 * is useless). Diagnostic only: used to scale one of the sound-mixer constants
 * and watch whether the engine band appears in an AUDIO_WAV capture. */
static DWORD WINAPI write_f32_thread(LPVOID)
{
    const char* e = getenv("ID_WRITE_F32");
    if (!e || !*e) return 0;
    char* end = NULL;
    const unsigned ea = (unsigned)strtoul(e, &end, 16);
    if (!end || *end != ',') return 0;
    const float v = (float)strtod(end + 1, NULL);
    /* Optional ",<seconds>": start writing only after that much wall time, so
     * one run can serve as its own control (before/after the write). */
    double start_s = 0.0;
    { char* c = strchr(end + 1, ',');
      if (c) start_s = strtod(c + 1, NULL); }
    const unsigned long long t0 = (unsigned long long)GetTickCount64();
    extern uint8_t* vm_base;
    for (;;) {
        Sleep(100);
        if (start_s > 0.0 &&
            (double)((unsigned long long)GetTickCount64() - t0) < start_s * 1000.0)
            continue;
        if (!vm_base || ea + 4u >= 0x14000000u) continue;
        /* Guest memory is BIG-endian; a host memcpy here stores the float
         * byte-reversed and the game reads garbage (measured: the boost run
         * got QUIETER because 0.9f landed as a huge exponent). */
        { uint32_t u; memcpy(&u, &v, 4);
          vm_base[ea + 0] = (uint8_t)(u >> 24); vm_base[ea + 1] = (uint8_t)(u >> 16);
          vm_base[ea + 2] = (uint8_t)(u >> 8);  vm_base[ea + 3] = (uint8_t)u; }
    }
}
#endif

#ifdef _WIN32
/* ID_TRACE_EA=<hex EA>: print 16 dwords from EA-0x10 once a second, forever.
 * The engine-sound object and its four cue handles only make sense as a TIME
 * SERIES: one snapshot cannot tell "never started" from "started then
 * stopped".  It needs its own thread -- the watchdog one stops after boot. */
extern "C" uint8_t* vm_base;
static DWORD WINAPI trace_ea_thread(LPVOID)
{
    const char* te = getenv("ID_TRACE_EA");
    if (!te || !*te) return 0;
    const unsigned ea = (unsigned)strtoul(te, NULL, 16);
    /* Poll fast and print on CHANGE (plus a 5 s heartbeat): the engine cue
     * flag is a sub-frame event, and a 500 ms sampler aliases it into "once
     * per sample". 20 ms resolution shows whether a start lasts one frame or
     * a few hundred ms. */
    unsigned last[16] = {0};
    int have_last = 0;
    unsigned long long hb = 0;
    for (;;) {
        Sleep(20);
        if (!vm_base) continue;
        const unsigned char* b2 = vm_base + ea - 16u;
        unsigned w[16];
        for (unsigned o = 0; o < 16u; o++) {
            const unsigned char* q = b2 + 4u * o;
            w[o] = ((unsigned)q[0] << 24) | ((unsigned)q[1] << 16) |
                   ((unsigned)q[2] << 8) | (unsigned)q[3];
        }
        int changed = !have_last;
        for (int o = 0; o < 16 && !changed; o++) if (w[o] != last[o]) changed = 1;
        const unsigned long long now = (unsigned long long)GetTickCount64();
        if (!changed && now - hb < 5000ull) continue;
        if (changed) hb = now;
        fprintf(stderr, "[trace-ea] t=%llums 0x%08X:", now, ea);
        for (int o = 0; o < 16; o++) fprintf(stderr, " %08X", w[o]);
        fprintf(stderr, "%c", 10);
        fflush(stderr);
        for (int o = 0; o < 16; o++) last[o] = w[o];
        have_last = 1;
    }
}
#endif

#ifdef _WIN32
/* ID_CAM_SCAN=1 ID_CAM_SCAN_GATE=<file>: at the gate, read the camera object's
 * matrix (0x100D2640 + 4, 8 floats) and look for a copy of it in guest memory
 * (the per-view config array), then for pointers to that copy (the host). */
static DWORD WINAPI cam_scan_thread(LPVOID)
{
    const char* gate = getenv("ID_CAM_SCAN_GATE");
    if (!gate) return 0;
    for (;;) {
        /* Check FIRST, sleep after: the field this probe was written for is set
         * within the first ~400 ms of the process, and a 200 ms initial sleep
         * armed the guard after the write had already landed. */
        FILE* f = fopen(gate, "rb");
        const int on = f != NULL;
        if (f) fclose(f);
        if (!on) { Sleep(200); continue; }
        extern uint8_t* vm_base;
        if (!vm_base) { continue; }
        const uint32_t obj = 0x100D2640u;
        unsigned char pat[32];
        memcpy(pat, vm_base + obj + 4, 32);
        fprintf(stderr, "[camscan] pattern:");
        for (int k = 0; k < 32; k++) fprintf(stderr, " %02X", pat[k]);
        fprintf(stderr, "%c", 10);
        const uint32_t lim = 0x14000000u;
        for (uint32_t ea = 0; ea + 32 <= lim; ea += 4) {
            if (memcmp(vm_base + ea, pat, 32) == 0) {
                fprintf(stderr, "[camscan] copy at 0x%08X%c", ea, 10);
                /* find a pointer to the copy in the heap */
                unsigned char pb[4];
                pb[0] = (unsigned char)(ea >> 24); pb[1] = (unsigned char)(ea >> 16);
                pb[2] = (unsigned char)(ea >> 8);  pb[3] = (unsigned char)ea;
                for (uint32_t q = 0x10000000u; q + 4 <= lim; q += 4) {
                    if (memcmp(vm_base + q, pb, 4) == 0) {
                        fprintf(stderr, "[camscan]   ptr at 0x%08X%c", q, 10);
                        fflush(stderr);
                    }
                }
            }
        }
        fflush(stderr);
        return 0;
    }
}
#endif

#ifdef _WIN32
/* ID_RIG_GATE=<file>: sample the camera rig object (*(race+40) = 0x10DE29A0)
 * matrices A (+0x34) and B (+0x04) for ~2 s after the gate appears.  These are
 * the two inputs of the 4x4 multiply in sub_1027C4 that produces the camera
 * state. */
static DWORD WINAPI rig_dump_thread(LPVOID)
{
    const char* gate = getenv("ID_RIG_GATE");
    if (!gate) return 0;
    for (;;) {
        Sleep(200);
        FILE* f = fopen(gate, "rb");
        const int on = f != NULL;
        if (f) fclose(f);
        if (!on) continue;
        extern uint8_t* vm_base;
        if (!vm_base) continue;
        const uint32_t rig = 0x100D2640u;   /* camera object: +72 dir, +84 pos */
        for (int n = 0; n < 12; n++) {
            Sleep(150);
            fprintf(stderr, "[rig] n=%d dir+48=", n);
            for (int k = 0; k < 3; k++) {
                uint32_t b = __builtin_bswap32(*(volatile uint32_t*)(vm_base + rig + 0x48 + 4 * k));
                float v; memcpy(&v, &b, 4); fprintf(stderr, "%.3f,", v);
            }
            fprintf(stderr, " pos+54=");
            for (int k = 0; k < 3; k++) {
                uint32_t b = __builtin_bswap32(*(volatile uint32_t*)(vm_base + rig + 0x54 + 4 * k));
                float v; memcpy(&v, &b, 4); fprintf(stderr, "%.3f,", v);
            }
            fprintf(stderr, " m+04=");
            for (int k = 0; k < 8; k++) {
                uint32_t b = __builtin_bswap32(*(volatile uint32_t*)(vm_base + rig + 0x04 + 4 * k));
                float v; memcpy(&v, &b, 4); fprintf(stderr, "%.3f,", v);
            }
            fprintf(stderr, "%c", 10);
            fflush(stderr);
        }
        return 0;
    }
}
#endif

#ifdef _WIN32
/* ID_CAM_GATE=<file>: when the gate appears, sample the race object's camera
 * list and print each camera's dir/pos/up + matrix for ~2 s.  The race object
 * address and offsets come from the page-guard run
 * (r27=0x100A8D90, camera list at +0x570, targets at +0x65C+0xC*i). */
static DWORD WINAPI cam_dump_thread(LPVOID)
{
    const char* gate = getenv("ID_CAM_GATE");
    if (!gate) return 0;
    for (;;) {
        Sleep(200);
        FILE* f = fopen(gate, "rb");
        const int on = f != NULL;
        if (f) fclose(f);
        if (!on) continue;
        extern uint8_t* vm_base;
        if (!vm_base) continue;
        for (int n = 0; n < 15; n++) {
            Sleep(120);
            const uint32_t r = 0x100A8D90u;
            const uint32_t list = *(volatile uint32_t*)(vm_base + r + 0x570);
            fprintf(stderr, "[camdump] n=%d list=0x%08X", n, list);
            for (int i = 0; i < 4; i++) {
                const uint32_t t = *(volatile uint32_t*)(vm_base + r + 0x65C + 0xC * i);
                (void)t;
                const float* tf = (const float*)(vm_base + r + 0x65C + 0xC * i);
                fprintf(stderr, " t%d=(%.3f,%.3f,%.3f)", i,
                        __builtin_bswap32(*(const uint32_t*)&tf[0]),
                        __builtin_bswap32(*(const uint32_t*)&tf[1]),
                        __builtin_bswap32(*(const uint32_t*)&tf[2]));
            }
            fprintf(stderr, "%c", 10);
            if (list >= 0x800000u && list < 0x14000000u) {
                for (int i = 0; i < 4; i++) {
                    const uint32_t o = *(volatile uint32_t*)(vm_base + list + 4 * i);
                    if (o < 0x800000u || o >= 0x14000000u) continue;
                    const float* q = (const float*)(vm_base + o);
                    float m0 = __builtin_bswap32(*(const uint32_t*)&q[0x04 / 4]);
                    float m1 = __builtin_bswap32(*(const uint32_t*)&q[0x08 / 4]);
                    float d0 = __builtin_bswap32(*(const uint32_t*)&q[0x78 / 4]);
                    float d1 = __builtin_bswap32(*(const uint32_t*)&q[0x7C / 4]);
                    float d2 = __builtin_bswap32(*(const uint32_t*)&q[0x80 / 4]);
                    float p0 = __builtin_bswap32(*(const uint32_t*)&q[0x84 / 4]);
                    float p1 = __builtin_bswap32(*(const uint32_t*)&q[0x88 / 4]);
                    float p2 = __builtin_bswap32(*(const uint32_t*)&q[0x8C / 4]);
                    fprintf(stderr, "[camdump]   obj[%d]=0x%08X m04=(%.3f,%.3f) dir=(%.3f,%.3f,%.3f) pos=(%.3f,%.3f,%.3f)%c",
                            i, o, m0, m1, d0, d1, d2, p0, p1, p2, 10);
                }
            }
            fflush(stderr);
        }
        return 0;
    }
}
#endif

#ifdef _WIN32
/* ID_GUARD_EA=<hex> ID_GUARD_GATE=<file>: when the gate appears, arm the
 * runtime's page guard on the 4 KB page holding that guest address.  Every
 * write to the page then logs the writing guest function and a guest call
 * stack -- this is how the writer of a state variable is identified. */
extern "C" void ppu_guard_page(uint32_t);
static DWORD WINAPI guard_gate_thread(LPVOID)
{
    const char* gate = getenv("ID_GUARD_GATE");
    const char* ea_s = getenv("ID_GUARD_EA");
    if (!gate || !ea_s) return 0;
    const uint32_t ea = (uint32_t)strtoul(ea_s, NULL, 0);
    for (;;) {
        Sleep(200);
        FILE* f = fopen(gate, "rb");
        const int on = f != NULL;
        if (f) fclose(f);
        if (!on) continue;
        /* ID_CHAIN_EA=<ea>: print *(ea) -> *(mgr) -> *(obj+0x28) (the camera
         * dispatch chain); with ID_GUARD_CHAIN=1 arm the guard on the OBJECT
         * page so writes to its vtable slot land in the log. */
        uint32_t target = ea;
        { const char* ce = getenv("ID_CHAIN_EA");
          if (ce) {
              const uint32_t c0 = (uint32_t)strtoul(ce, NULL, 0);
              extern uint8_t* vm_base;
              const uint32_t p1 = vm_base ? *(volatile uint32_t*)(vm_base + c0) : 0;
              const uint32_t p2 = (vm_base && p1 < 0x14000000u) ? *(volatile uint32_t*)(vm_base + p1) : 0;
              const uint32_t p3 = (vm_base && p2 < 0x14000000u) ? *(volatile uint32_t*)(vm_base + p2 + 0x28) : 0;
              fprintf(stderr, "[chain] *(0x%08X)=0x%08X -> *()=0x%08X -> *(+0x28)=0x%08X\n", c0, p1, p2, p3);
              fflush(stderr);
              if (getenv("ID_GUARD_CHAIN") && p2) target = p2;
          } }
        /* ID_POKE_EA=<ea> ID_POKE_VAL=<u8>: write one guest byte at the same
         * moment (used to flip a suspected view/flag byte and observe). */
        { const char* pe = getenv("ID_POKE_EA");
          if (pe) {
              const uint32_t pea = (uint32_t)strtoul(pe, NULL, 0);
              const uint32_t pv = (uint32_t)strtoul(getenv("ID_POKE_VAL") ? getenv("ID_POKE_VAL") : "0", NULL, 0);
              extern uint8_t* vm_base;
              if (vm_base && pea < 0x14000000u) {
                  const uint8_t before = *(volatile uint8_t*)(vm_base + pea);
                  *(volatile uint8_t*)(vm_base + pea) = (uint8_t)pv;
                  fprintf(stderr, "[poke] 0x%08X: %u -> %u\n", pea, before, pv);
                  fflush(stderr);
              }
          } }
        /* ID_POKE32="ea=val[,ea=val...]": write 32-bit words once, before the
         * guest runs.  Diagnostic only: it answers "does this field matter?"
         * by putting the value a working run has into the field ours lacks.
         * ID_ENGINE_SOUND.md 79.x records what was learned with it. */
        { static int done; if (!done) { done = 1;
          const char* e = getenv("ID_POKE32");
          if (e && *e) { extern uint8_t* vm_base;
            const char* p = e;
            while (*p) {
              char* end = NULL;
              const unsigned long ea = strtoul(p, &end, 0);
              if (!end || *end != '=') break;
              p = end + 1;
              const unsigned long v = strtoul(p, &end, 0);
              if (vm_base && ea < 0x14000000ul) {
                  *(volatile uint32_t*)(vm_base + ea) = (uint32_t)__builtin_bswap32((uint32_t)v);
                  fprintf(stderr, "[poke32] *(0x%08lX) = 0x%08lX%c", ea, v, 10);
              }
              if (!end) break;
              p = end;
              while (*p == ',' || *p == ' ') p++;
            }
            fflush(stderr);
          } } }
        /* ID_CAM_POKE=<i>: negate the target-table vector (race+1568+12*i)
         * so camera i looks the opposite way.  If the rendered view flips,
         * that camera object is the one the renderer uses. */
        { const char* cp = getenv("ID_CAM_POKE");
          if (cp) {
              extern uint8_t* vm_base;
              const uint32_t i = (uint32_t)strtoul(cp, NULL, 0);
              const uint32_t tea = 0x100A8D90u + 1568u + 12u * i;
              if (vm_base) {
                  for (int k = 0; k < 3; k++) {
                      uint32_t b = *(volatile uint32_t*)(vm_base + tea + 4 * k);
                      *(volatile uint32_t*)(vm_base + tea + 4 * k) = b ^ 0x80000000u;
                  }
                  fprintf(stderr, "[campoke] target table cam%u negated at 0x%08X\n", i, tea);
                  fflush(stderr);
              }
          } }
        fprintf(stderr, "[guard] arming page for guest 0x%08X\n", target);
        /* Re-arm instead of returning: the page is often still uncommitted when
         * this thread first runs, and the runtime's demand-commit VirtualAlloc
         * for that range REPLACES the protection, silently dropping the guard.
         * That is why a watch armed at boot reported nothing for a field that is
         * demonstrably written 150-400 ms in. */
        for (int rep = 0; rep < 400; rep++) {
            ppu_guard_page(target);
            Sleep(50);
        }
        return 0;
    }
}
#endif

#ifdef _WIN32
/* ID_VM_DUMP_GATE=<file> ID_VM_DUMP_DIR=<dir>: every time the gate file
 * appears (remove it to re-arm), write the 256 MB guest main memory to
 * <dir>m_NN.bin.  Three dumps -- two in one camera view, one in the other --
 * diffed offline isolate the view-mode state: bytes identical within a view but
 * different across views. */
extern "C" uint8_t* vm_base;
static DWORD WINAPI vm_dump_thread(LPVOID)
{
    const char* gate = getenv("ID_VM_DUMP_GATE");
    const char* dir  = getenv("ID_VM_DUMP_DIR");
    if (!gate || !dir) return 0;
    int n = 0, armed = 1;
    fprintf(stderr, "[vmdump] ready gate=%s\n", gate);
    for (;;) {
        Sleep(150);
        FILE* f = fopen(gate, "rb");
        const int on = f != NULL;
        if (f) fclose(f);
        if (!on) { armed = 1; continue; }
        if (!armed) continue;
        armed = 0;
        char path[600];
        snprintf(path, sizeof path, "%s\\vm_%02d.bin", dir, n++);
        FILE* w = fopen(path, "wb");
        if (w) {
            /* The VM is VirtualAlloc(MEM_RESERVE) and committed lazily by the
             * fault handler; a bulk fwrite over reserved pages wrote 0 bytes.
             * Commit the range first, then write and report the count. */
            /* ID_VM_DUMP_HI=<hex>: dump 0..HI (default 0x14000000 = 256 MB
             * main + 64 MB heap).  This title's sound objects live above
             * that window (observed 0x112xxxxx / 0x192xxxxx). */
            static unsigned dump_hi = 0;
            if (!dump_hi) { const char* e = getenv("ID_VM_DUMP_HI");
                            dump_hi = (e && *e) ? (unsigned)strtoul(e, NULL, 16)
                                                : 0x14000000u; }
            unsigned hi = dump_hi > 0x1000000u ? dump_hi : 0x1000000u;
            if (!VirtualAlloc(vm_base, hi, MEM_COMMIT, PAGE_READWRITE))
                fprintf(stderr, "[vmdump] commit failed (%lu)\n", GetLastError());
            /* ID_VM_DUMP_LO=<hex>: dump only [LO, HI). The CRI heap is 2 MB,
             * so a bounded window turns a 1.4 GB one-shot dump into 2 MB that
             * can be taken several times a second -- which is what catching a
             * one-second sound effect needs. */
            static unsigned dump_lo = 0;
            if (!dump_lo) { const char* e = getenv("ID_VM_DUMP_LO");
                            dump_lo = (e && *e) ? (unsigned)strtoul(e, NULL, 16) : 0u; }
            if (dump_lo && dump_lo < hi) {
                if (!VirtualAlloc(vm_base + dump_lo, hi - dump_lo, MEM_COMMIT, PAGE_READWRITE))
                    fprintf(stderr, "[vmdump] commit failed (%lu)\n", GetLastError());
                fseek(w, (long)dump_lo, SEEK_SET);
                const size_t got = fwrite(vm_base + dump_lo, 1, hi - dump_lo, w);
                fprintf(stderr, "[vmdump] %s -> %u bytes [0x%08X..0x%08X]\n",
                        path, (unsigned)got, dump_lo, hi);
                fflush(w);
                if (got != (size_t)(hi - dump_lo)) fprintf(stderr, "[vmdump] SHORT write\n");
                fclose(w);
                continue;
            }
            const size_t got = fwrite(vm_base, 1, hi, w);   /* 256MB main + 64MB heap */
            fclose(w);
            fprintf(stderr, "[vmdump] %s -> %zu bytes\n", path, got);
            fprintf(stderr, "[vmdump] wrote %s\n", path);
            fflush(stderr);
        }
    }
    return 0;
}
#endif

#ifdef _WIN32
/* Print the host address of the look-at function and the module base so a
 * debugger can break at it and read ctx->gpr[3..6] (the guest arguments). */
extern void func_004B19EC(ppu_context*);
static void print_lookat_addr(void)
{
    HMODULE base = GetModuleHandleA(NULL);
    fprintf(stderr, "[lookat] host=0x%llX base=0x%llX off=0x%llX\n",
            (unsigned long long)(uintptr_t)&func_004B19EC,
            (unsigned long long)(uintptr_t)base,
            (unsigned long long)((uintptr_t)&func_004B19EC - (uintptr_t)base));
    fflush(stderr);
}
#endif

int main(int argc, char** argv)
{
    if (argc < 2) {
        printf("usage: %s <PPU ELF>\n", argv[0]);
        return 2;
    }

#ifdef _WIN32
#pragma comment(lib, "winmm.lib")
    /* 1 ms timer resolution. The default granularity is about 15.6 ms, which
     * inflates every shorter wait the title makes and throttles the whole
     * thing. POSIX timers are already fine-grained. */
    timeBeginPeriod(1);
    setvbuf(stdout, NULL, _IONBF, 0);   /* unbuffered: do not lose prints on a kill */
#endif

    printf("=== ps3recomp game runner ===\n");

    /* Build extensions (port_extension.h): null unless one is registered. */
    if (auto prepare = port_extension()->prepare) prepare(argv[1]);

    if (!alloc_guest_vm()) {
        fprintf(stderr, "ERROR: could not allocate the guest address space\n");
        return 1;
    }

    boot_mark("guest VM + executable mapped");
    uint32_t entry = ppu_load_elf(argv[1]);
    boot_mark("ELF loaded (ppu_load_elf)");
    if (!entry) {
        fprintf(stderr, "ERROR: could not load %s\n", argv[1]);
        return 1;
    }

    { const char* wd = getenv("ID_WATCHDOG");
      if (wd && *wd) wd_period = atol(wd); }

    derive_vfs_root(argv[1]);
    printf("[boot] VFS root: %s\n", ppu_vfs_root);

    ppu_recomp_register();   /* lifted function table -> address map */
    boot_mark("lifted function table registered");
    ps3_load_prx_modules();  /* this game's lifted system PRX, if it has any */
    ppu_hle_init();          /* firmware import NID -> HLE handlers */
    ppu_sysprx_register();   /* boot-critical CRT */
    ppu_fs_register();       /* cellFs over the game directory */
    lv2_init_syscalls();     /* the lv2 syscall table */
    boot_mark("HLE + syscall tables ready");

    /* Install the guest-callback hook, then start the frame clock. It no-ops
     * until the title registers its vblank and flip handlers during init. */
    g_ps3_guest_caller = harness_guest_caller;
    if (auto start = port_extension()->start) start(argv[1]);
    /* stop runs once at process exit, whichever path ends the run. */
    if (port_extension()->stop) std::atexit(port_extension_stop_once);
    CreateThread(NULL, 4u * 1024 * 1024, frame_clock, NULL, 0, NULL);
    /* PS3_SAMPLE=<ms>: guest-function sampling profiler (runtime/ppu/ppu_loader.cpp).
     * Previously only the toolkit's boot harness started it, so the port had no way
     * to answer "does guest function X ever execute?" -- needed for the ADX2 SE
     * render entries (0x437080/0x437150/0x437530/0x4376D0), which are called
     * directly, so their absence from every pointer table proves nothing. */
    { extern void ps3_sampler_start(void); ps3_sampler_start(); }
#ifdef _WIN32
#ifdef _WIN32
    print_lookat_addr();
#endif
    if (getenv("ID_WRITE_F32"))
        CreateThread(NULL, 128u * 1024, write_f32_thread, NULL, 0, NULL);
    if (getenv("ID_TRACE_EA"))
        CreateThread(NULL, 256u * 1024, trace_ea_thread, NULL, 0, NULL);
    if (getenv("ID_CAM_SCAN_GATE"))
        CreateThread(NULL, 256u * 1024, cam_scan_thread, NULL, 0, NULL);
    if (getenv("ID_RIG_GATE"))
        CreateThread(NULL, 256u * 1024, rig_dump_thread, NULL, 0, NULL);
    if (getenv("ID_CAM_GATE"))
        CreateThread(NULL, 256u * 1024, cam_dump_thread, NULL, 0, NULL);
    if (getenv("ID_GUARD_GATE"))
        CreateThread(NULL, 256u * 1024, guard_gate_thread, NULL, 0, NULL);
    if (getenv("ID_VM_DUMP_GATE"))
        CreateThread(NULL, 256u * 1024, vm_dump_thread, NULL, 0, NULL);
    if (getenv("ID_PERF_THREADS"))
        CreateThread(NULL, 128u * 1024, perf_threads_thread, NULL, 0, NULL);
#endif

    /* ID_WATCHDOG=<seconds>: every <n> seconds, print every guest thread's guest
     * lr / r3 / sp with the frames above it, plus which HLE each thread is
     * inside right now.
     *
     * This is the one view that answers "what is the title waiting for" when the
     * stall is invisible to every other instrument: a thread parked in a
     * lwmutex/lwcond, or in an infinite event-queue receive, never reaches a
     * syscall the [WAIT] tracer prints, and the guest-PC sampler only ever sees
     * ntdll. The toolkit's boot harness has this (tests/boot_main.cpp:
     * dump_threads) and the port did not -- which is why a 10-minute stall on the
     * opening movie could only be described as "nothing happens" instead of
     * "thread 10 is parked in this receive". */
    if (wd_period > 0) {
        CreateThread(NULL, 256u * 1024, watchdog_thread, NULL, 0, NULL);
        fprintf(stderr, "[watchdog] every %ld s%c", wd_period, 10);
    }

    printf("\n[boot] dispatching entry OPD 0x%08X (stack top 0x%08X)\n\n",
           entry, STACK_TOP);

    /* A title that reads its own stack bounds (to find data its parent left
     * below the top, say) gets the stack it really runs on. */
    g_ppu_main_stack_addr = STACK_TOP - STACK_SIZE;
    g_ppu_main_stack_size = STACK_SIZE;

    /* ID_GUARD_SYNC_EA=<hex>: arm the page guard HERE, in the main thread,
     * before a single guest instruction runs.
     *
     * The polling thread version armed ~200 ms in, and the field it was aimed at
     * (ADX2 root config +0x60) is written between 150 and 400 ms; worse, the
     * runtime's demand-commit VirtualAlloc replaces a page's protection, so a
     * guard installed early can be silently dropped. Arming here removes both
     * races: the page cannot be committed-and-protected later than this. */
    { const char* g = getenv("ID_GUARD_SYNC_EA");
      if (g && *g) {
          extern void ppu_guard_page(uint32_t);
          const uint32_t gea = (uint32_t)strtoul(g, NULL, 0);
          extern uint8_t* vm_base;
          /* Commit the page FIRST. A PAGE_GUARD on a reserved page is destroyed
           * by the demand-commit VirtualAlloc that runs when the guest first
           * touches it -- which is exactly the write we are hunting, so the
           * guard reported nothing for a field that is provably written. */
          /* Touch the page so the runtime's fault handler commits it. Committing
           * after arming would replace the protection and drop PAGE_GUARD. */
          if (vm_base) { volatile uint8_t t = vm_base[gea & ~0xFFFu]; (void)t; }
          ppu_guard_page(gea);
          fprintf(stderr, "[guard-sync] armed before entry dispatch on 0x%s\n", g);
          fflush(stderr);
      } }

    /* Is the lifted code's INLINE memory model still armed at this point?
     * Every lifted function takes a snapshot of vm_inline_* at entry; an inline
     * store never reaches the vm_write* helpers, so a watch armed afterwards is
     * blind to it. Three values in the CRI descriptor (0x2000 / 3 / 2) appear
     * with no observable writer -- if these are still 1 while PPU_WWATCH is
     * set, every store in the call chain bypasses the watch and that explains
     * all of them. */
    { extern int vm_inline_ok, vm_inline_st_ok;
      fprintf(stderr, "[inline] before entry: vm_inline_ok=%d vm_inline_st_ok=%d"
              " (PPU_WWATCH=%s)%c",
              vm_inline_ok, vm_inline_st_ok, getenv("PPU_WWATCH") ? "set" : "unset", 10);
      fflush(stderr); }

    boot_mark("guest entry about to run");
    int rc = run_guest(entry, STACK_TOP);
    printf("\n[boot] ppu_run returned %d (entry function unwound)\n", rc);

    /* A title that called sys_process_exit never reaches this line: that path
     * ends in the host exit(). Getting here means the entry function returned
     * instead, so hand back the status the guest published if it published
     * one. Returning a hardcoded 0 would report success for a run that never
     * got anywhere. */
    return g_sys_process_exit_called ? (int)g_sys_process_exit_code : 0;
}
