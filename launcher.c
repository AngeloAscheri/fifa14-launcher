/* Launcher de FIFA 14 Históricos: pantalla completa antes del juego, manejable con mando (modo juego de Steam).
 *
 *   fifa14-launcher [--ventana] [--segundos N] -- <comando del motor...>
 *
 * Corre "<motor> comprobar" y, si el usuario elige actualizar, "<motor> actualizar". El motor contesta por stdout,
 * una orden por línea:
 *   LOCAL <v>   REMOTO <v>   NOVEDAD <texto>   TAMANO <bytes>
 *   ALDIA | NUEVA | SINRED | SINSERVIDOR | TOPE <hora> | ERROR <texto>      (fin de "comprobar"; SINSERVIDOR: todavía no hay dónde buscar)
 *   AJUSTES auto|fijo <ancho> <alto> <calidad 0-3> <msaa 0|2|4> <vsync 0-2> <pantalla completa 0|1> <límite 0|16|33>   (al empezar "comprobar")
 *   JUGABILIDAD 14|recomendado|personalizado <velocidad 0-4> <inercia 0|1>   (al empezar "comprobar")
 *   PERFIL sano|roto|falta   COPIA <id> <texto>      (al empezar "comprobar" y después de arreglar el perfil)
 *   PARTIDAS nueva|vieja <versión de los datos puestos>   VIEJAS <huella> <cantidad> <versión> <nombres>   (partidas.py; vacía la lista)
 *   PARTIDASOK <texto> | PARTIDASMAL <texto>          (durante "partidas:usar:<huella>" y "partidas:nueva", botón X, Partidas)
 *   PERFILOK <texto> | PERFILMAL <texto>              (durante "perfil:volver:<id>" y "perfil:nuevo", botón X, Perfil)
 *   PROGRESO <0-100> <texto>   LISTO   ERROR <texto>  (durante "actualizar" y "reparar"; este además ARREGLADOS <n>)
 *   INFORMEOK <texto> | INFORMEMAL <texto>          (durante "informe": deja un .zip en el Escritorio)
 *   INFORMEENVIADO <texto>                          (durante "informe:enviar"; si no se pudo enviar, INFORMEOK: quedó en el Escritorio)
 *   DESTINO   CIERRE <cuándo>                       (al empezar "comprobar": hay a dónde enviar; el juego terminó mal y todavía no se preguntó)
 * Ajustes (botón Y): al salir, si cambió la jugabilidad, corre "<motor> jugabilidad:14|recomendado|personalizado:V:I"; si cambió algo de los gráficos, corre "<motor> ajustes:auto|fijo:<ancho>:<alto>:...", que lo escribe en fifasetup.ini.
 * Siempre termina con código 0: después de él, Lutris abre el juego pase lo que pase.
 * En Windows no hay Lutris: sin "--", usa <base>/bin/python/python.exe con motor.py (base = la carpeta de arriba de la del .exe) y al
 * terminar abre él mismo el juego (<base>/config/juego y config/exe) y espera a que se cierre (para que Steam lo vea abierto).
 *
 * SDL2 se carga con dlopen (Bazzite/SteamOS lo traen): si falta, sale enseguida y el juego abre igual.
 * Las letras vienen en fuente_atlas.h (armar_fuente.py), así que no hace falta SDL_ttf.
 */
#define _GNU_SOURCE
#ifdef _WIN32
#define __USE_MINGW_ANSI_STDIO 1
#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <shellapi.h>
#undef CreateWindow          /* macro de windows.h: choca con S.CreateWindow */
#else
#include <features.h>
#undef __GLIBC_USE_C23_STRTOL       /* si no, strtol y sscanf piden glibc 2.38 y no anda en sistemas de un par de años */
#define __GLIBC_USE_C23_STRTOL 0
#undef __GLIBC_USE_C2X_STRTOL
#define __GLIBC_USE_C2X_STRTOL 0
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#endif
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "fuente_atlas.h"

/* ------------------------------------------------------------------ SDL2 mínimo (ABI estable de SDL 2.x) */
typedef struct { int x, y, w, h; } Rect;
typedef struct { uint32_t formato; int w, h, hz; void *datos; } Modo;
typedef union { uint32_t type; uint8_t raw[56]; } Evento;
#define INIT_VIDEO 0x20u
#define INIT_JOYSTICK 0x200u
#define INIT_GAMECONTROLLER 0x2000u
#define INIT_EVENTS 0x4000u
#define WINPOS_CENTRADO 0x2FFF0000
#define WIN_FULLSCREEN_DESKTOP 0x1001u
#define WIN_RESIZABLE 0x20u
#define WIN_ALLOW_HIGHDPI 0x2000u
#define REND_ACCELERATED 2u
#define REND_VSYNC 4u
#define PIXEL_ARGB8888 0x16362004u
#define BLEND 1
#define EV_QUIT 0x100
#define EV_KEYDOWN 0x300
#define EV_MOUSEDOWN 0x401
#define EV_JOYBUTTONUP 0x604
#define EV_CBUTTONUP 0x652
#define EV_JOYBUTTONDOWN 0x603
#define EV_JOYADDED 0x605
#define EV_JOYHAT 0x602
#define EV_CAXIS 0x650
#define EV_CBUTTONDOWN 0x651
#define EV_CADDED 0x653
#define EV_FINGERDOWN 0x700

static struct {
    int (*Init)(uint32_t);
    void (*Quit)(void);
    const char *(*GetError)(void);
    int (*SetHint)(const char *, const char *);
    void *(*CreateWindow)(const char *, int, int, int, int, uint32_t);
    void *(*CreateRenderer)(void *, int, uint32_t);
    int (*GetRendererOutputSize)(void *, int *, int *);
    int (*SetRenderDrawColor)(void *, uint8_t, uint8_t, uint8_t, uint8_t);
    int (*SetRenderDrawBlendMode)(void *, int);
    int (*RenderClear)(void *);
    int (*RenderFillRect)(void *, const Rect *);
    void (*RenderPresent)(void *);
    void *(*CreateTexture)(void *, uint32_t, int, int, int);
    int (*UpdateTexture)(void *, const Rect *, const void *, int);
    int (*SetTextureBlendMode)(void *, int);
    int (*SetTextureColorMod)(void *, uint8_t, uint8_t, uint8_t);
    int (*SetTextureAlphaMod)(void *, uint8_t);
    int (*RenderCopy)(void *, void *, const Rect *, const Rect *);
    int (*PollEvent)(Evento *);
    int (*NumJoysticks)(void);
    int (*IsGameController)(int);
    void *(*GameControllerOpen)(int);
    void *(*JoystickOpen)(int);
    int (*GetWindowDisplayIndex)(void *);
    int (*GetDesktopDisplayMode)(int, Modo *);
    int (*GetNumDisplayModes)(int);
    int (*GetDisplayMode)(int, int, Modo *);
    void (*Delay)(uint32_t);
    int (*ShowCursor)(int);
    void (*DestroyRenderer)(void *);
    void (*DestroyWindow)(void *);
} S;

static int cargar_sdl(void) {
#ifdef _WIN32
    HMODULE h = LoadLibraryA("SDL2.dll");       /* al lado del .exe */
#define BUSCAR(n) (void *)GetProcAddress(h, n)
#else
    void *h = dlopen("libSDL2-2.0.so.0", RTLD_NOW);
#define BUSCAR(n) dlsym(h, n)
#endif
    if (!h) return 0;
#ifdef _WIN32
    void (*listo)(void) = (void (*)(void))GetProcAddress(h, "SDL_SetMainReady");
    if (listo) listo();
#endif
#define F(campo, nombre) if (!(*(void **)&S.campo = BUSCAR("SDL_" nombre))) return 0;
    F(Init, "Init") F(Quit, "Quit") F(GetError, "GetError") F(SetHint, "SetHint")
    F(CreateWindow, "CreateWindow") F(CreateRenderer, "CreateRenderer")
    F(GetRendererOutputSize, "GetRendererOutputSize") F(SetRenderDrawColor, "SetRenderDrawColor")
    F(SetRenderDrawBlendMode, "SetRenderDrawBlendMode") F(RenderClear, "RenderClear")
    F(RenderFillRect, "RenderFillRect") F(RenderPresent, "RenderPresent") F(CreateTexture, "CreateTexture")
    F(UpdateTexture, "UpdateTexture") F(SetTextureBlendMode, "SetTextureBlendMode")
    F(SetTextureColorMod, "SetTextureColorMod") F(SetTextureAlphaMod, "SetTextureAlphaMod")
    F(RenderCopy, "RenderCopy") F(PollEvent, "PollEvent") F(NumJoysticks, "NumJoysticks")
    F(IsGameController, "IsGameController") F(GameControllerOpen, "GameControllerOpen")
    F(GetWindowDisplayIndex, "GetWindowDisplayIndex") F(GetDesktopDisplayMode, "GetDesktopDisplayMode")
    F(GetNumDisplayModes, "GetNumDisplayModes") F(GetDisplayMode, "GetDisplayMode")
    F(JoystickOpen, "JoystickOpen") F(Delay, "Delay") F(ShowCursor, "ShowCursor")
    F(DestroyRenderer, "DestroyRenderer") F(DestroyWindow, "DestroyWindow")
#undef F
    return 1;
}

static uint32_t ev_u32(const Evento *e, int off) { uint32_t v; memcpy(&v, e->raw + off, 4); return v; }

/* ------------------------------------------------------------------ estado */
enum { BUSCANDO, ALDIA, NUEVA, ACTUALIZANDO, LISTO, FALLO, SINRED };
static int estado = BUSCANDO;
static char tope[16] = "";    /* con el tope de descarga del día agotado, la hora en que se renueva */
static int sin_servidor = 0;   /* no hay servidor configurado: ni buscar ni reparar */
static char v_local[64] = "?", v_remoto[64] = "", texto_error[256] = "", texto_progreso[128] = "Preparando...";
static char novedades[10][200];
static int opcion = 0;              /* con versión nueva: 0 actualizar, 1 jugar sin actualizar */
static int n_novedades = 0, progreso = 0;
static long long tamano = -1;
static double t_estado = 0;   /* cuándo se entró al estado actual */
static int hay_controller = 0;
static int primera = 0;         /* todavía no hay ninguna versión puesta: instala solo y, si falla, no abre el juego */

#ifdef _WIN32
static double ahora(void) { return GetTickCount64() / 1000.0; }
#else
static double ahora(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
#endif
/* ajustes gráficos (fifasetup.ini) */
typedef struct { int autom, w, h, calidad, msaa, vsync, completa, limite; } Ajustes;
static Ajustes aj, aj_ini;             /* lo elegido y lo que hay en el archivo */
static int aj_hay = 0, en_ajustes = 0, aj_fila = 0;
enum { J_NADA, J_14, J_RECOMENDADO, J_PERSONALIZADO };     /* jugabilidad; J_NADA = el motor no la dijo y la fila no aparece */
typedef struct { int modo, vel, inercia; } Jugab;          /* vel e inercia solo cuentan en el personalizado */
static Jugab jg, jg_ini;
static struct { int w, h; } resol[64];
static int n_resol = 0, pant_w = 0, pant_h = 0, en_gamescope = 0;

/* perfil del juego: copias guardadas por el motor. pf_paso: 0 elegir, 1 confirmar, 2 trabajando, 3 resultado */
static struct { char id[24], texto[150]; } copias[8];
static int n_copias = 0, pf_hay = 0, pf_roto = 0, pf_falta = 0, pf_paso = 0, pf_fila = 0, en_perfil = 0, pf_bien = 0;
static char pf_texto[200] = "";

/* partidas empezadas con otra versión del parche (partidas.py). pt_paso: como pf_paso */
#define PT_FILAS 7                      /* las que entran en la pantalla */
static struct { char id[72], version[40], nombres[130]; int n; } viejas[24];
static int n_viejas = 0, pt_vieja = 0, pt_paso = 0, pt_fila = 0, en_partidas = 0, pt_bien = 0;
static char pt_version[40] = "", pt_texto[200] = "";

/* ayuda (botón X): perfil, partidas, reparar e informe. ay_paso: 0 lista, 1 confirmar reparar, 2 armando el informe, 3 resultado,
   4 preguntar si se envía, 5 dijo que sí y falta que el motor termine de buscar versiones */
enum { AY_PERFIL, AY_PARTIDAS, AY_REPARAR, AY_INFORME, AY_N };
static int en_ayuda = 0, ay_paso = 0, ay_fila = 0, ay_bien = 0, reparando = 0, arreglados = 0;
static char ay_texto[200] = "";
/* informe: hay_destino (se puede enviar), cierre (1 falta preguntar, 2 preguntado), ay_solo (la pregunta salió sola, no desde la lista),
   ay_envia (0 no enviar, que es lo que viene elegido; 1 enviar o armar), ay_enviado, cierre_visto (anotarlo al salir) */
static int hay_destino = 0, cierre = 0, ay_solo = 0, ay_envia = 0, ay_enviado = 0, cierre_visto = 0;
static char cierre_cuando[40] = "";
static double t_ayuda = 0;
#define ESPERA_PREGUNTA 20

static void cambiar(int e) { estado = e; t_estado = ahora(); }

/* ------------------------------------------------------------------ motor (proceso hijo, lectura sin bloquear) */
static char motor_buf[4096];
static size_t motor_len = 0;

#ifdef _WIN32
static wchar_t base[1024];                      /* C:\Users\...\AppData\Local\fifa14-historicos */
static HANDLE motor_proc = NULL, motor_tubo = NULL;

static void motor_lanzar(const char *orden) {
    wchar_t cmd[2600];
    swprintf(cmd, 2600, L"\"%ls\\bin\\python\\python.exe\" -X utf8 \"%ls\\bin\\motor.py\" %hs", base, base, orden);
    SECURITY_ATTRIBUTES sa = {sizeof sa, NULL, TRUE};
    HANDLE w, nul = CreateFileW(L"NUL", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    if (!CreatePipe(&motor_tubo, &w, &sa, 0)) { motor_tubo = NULL; return; }
    SetHandleInformation(motor_tubo, HANDLE_FLAG_INHERIT, 0);
    STARTUPINFOW si = {.cb = sizeof si, .dwFlags = STARTF_USESTDHANDLES, .hStdInput = nul, .hStdOutput = w, .hStdError = nul};
    PROCESS_INFORMATION pi;
    motor_len = 0;
    if (CreateProcessW(NULL, cmd, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, base, &si, &pi)) {
        CloseHandle(pi.hThread); motor_proc = pi.hProcess;
    } else fprintf(stderr, "launcher: no se pudo abrir el motor (%lu)\n", GetLastError());
    CloseHandle(w); CloseHandle(nul);           /* si no abrió, la lectura ve el final enseguida y muestra el error */
}

static int motor_abierto(void) { return motor_tubo != NULL; }
static int motor_vivo(void) { return motor_proc != NULL; }
/* >0 bytes, 0 = terminó, -1 = nada por ahora */
static int motor_bytes(char *dst, size_t n) {
    DWORD hay = 0, leidos = 0;
    if (!PeekNamedPipe(motor_tubo, NULL, 0, NULL, &hay, NULL)) return 0;
    if (!hay) return -1;
    return ReadFile(motor_tubo, dst, hay < n ? hay : (DWORD)n, &leidos, NULL) ? (int)leidos : 0;
}
static void motor_esperar(void) { WaitForSingleObject(motor_proc, INFINITE); CloseHandle(motor_proc); motor_proc = NULL; }
static void motor_cerrar(void) { CloseHandle(motor_tubo); motor_tubo = NULL; if (motor_proc) motor_esperar(); }
static void motor_cortar(void) { TerminateProcess(motor_proc, 1); }
#else
static char **motor_cmd;
static int motor_n;
static pid_t motor_pid = -1;
static int motor_fd = -1;

static void motor_lanzar(const char *orden) {
    int p[2];
    if (pipe(p) != 0) return;
    pid_t pid = fork();
    if (pid == 0) {
        dup2(p[1], 1);
        close(p[0]); close(p[1]);
        char **argv = calloc(motor_n + 2, sizeof(char *));
        for (int i = 0; i < motor_n; i++) argv[i] = motor_cmd[i];
        argv[motor_n] = (char *)orden;
        execvp(argv[0], argv);
        printf("ERROR no se pudo abrir el motor (%s)\n", strerror(errno));
        _exit(1);
    }
    close(p[1]);
    fcntl(p[0], F_SETFL, O_NONBLOCK);
    motor_pid = pid; motor_fd = p[0]; motor_len = 0;
}

static int motor_abierto(void) { return motor_fd >= 0; }
static int motor_vivo(void) { return motor_pid > 0; }
static int motor_bytes(char *dst, size_t n) { return (int)read(motor_fd, dst, n); }
static void motor_esperar(void) { int st; waitpid(motor_pid, &st, 0); motor_pid = -1; }
static void motor_cerrar(void) { close(motor_fd); motor_fd = -1; motor_esperar(); }
static void motor_cortar(void) { kill(motor_pid, SIGTERM); }
#endif

static void copiar(char *dst, size_t n, const char *src) { snprintf(dst, n, "%s", src); }

static void motor_linea(char *l) {
    size_t n = strlen(l);
    if (n && l[n - 1] == '\r') l[n - 1] = 0;       /* Python en Windows termina las líneas con \r\n */
    Ajustes a; char modo[8];
    if (sscanf(l, "AJUSTES %7s %d %d %d %d %d %d %d", modo, &a.w, &a.h, &a.calidad, &a.msaa, &a.vsync, &a.completa, &a.limite) == 8) {
        a.autom = !strcmp(modo, "auto");
        aj_ini = aj = a; aj_hay = 1;
    }
    else if (!strncmp(l, "JUGABILIDAD ", 12)) {
        char m[24] = ""; jg.vel = 2; jg.inercia = 0;
        sscanf(l + 12, "%23s %d %d", m, &jg.vel, &jg.inercia);
        jg.modo = m[0] == 'p' ? J_PERSONALIZADO : m[0] == 'r' ? J_RECOMENDADO : J_14;
        if (jg.modo != J_PERSONALIZADO) { jg.vel = 2; jg.inercia = 0; }        /* el personalizado arranca igual que el recomendado */
        if (jg.vel < 0 || jg.vel > 4) jg.vel = 2;
        jg_ini = jg;
    }
    else if (!strncmp(l, "PERFIL ", 7)) { pf_hay = 1; pf_roto = !strcmp(l + 7, "roto"); pf_falta = !strcmp(l + 7, "falta"); n_copias = 0; }
    else if (!strncmp(l, "COPIA ", 6) && n_copias < 8) {
        char *esp = strchr(l + 6, ' ');
        if (esp) { *esp = 0; copiar(copias[n_copias].id, 24, l + 6); copiar(copias[n_copias++].texto, 150, esp + 1); }
    }
    else if (!strncmp(l, "PARTIDASOK", 10) || !strncmp(l, "PARTIDASMAL", 11)) {
        pt_bien = l[8] == 'O';
        copiar(pt_texto, sizeof pt_texto, strchr(l, ' ') ? strchr(l, ' ') + 1 : "");
        pt_paso = 3;
    }
    else if (!strncmp(l, "PARTIDAS ", 9)) {
        pt_vieja = !strncmp(l + 9, "vieja", 5); n_viejas = 0;
        copiar(pt_version, sizeof pt_version, strchr(l + 9, ' ') ? strchr(l + 9, ' ') + 1 : "");
    }
    else if (!strncmp(l, "VIEJAS ", 7) && n_viejas < 24) {
        int k = 0;
        if (sscanf(l + 7, "%71s %d %39s %n", viejas[n_viejas].id, &viejas[n_viejas].n, viejas[n_viejas].version, &k) == 3)
            copiar(viejas[n_viejas++].nombres, 130, l + 7 + k);
    }
    else if (!strncmp(l, "PERFILOK", 8) || !strncmp(l, "PERFILMAL", 9)) {
        pf_bien = l[6] == 'O';
        copiar(pf_texto, sizeof pf_texto, strchr(l, ' ') ? strchr(l, ' ') + 1 : "");
        pf_paso = 3;
    }
    else if (!strncmp(l, "INFORMEOK", 9) || !strncmp(l, "INFORMEMAL", 10)) {
        ay_bien = l[7] == 'O';
        copiar(ay_texto, sizeof ay_texto, strchr(l, ' ') ? strchr(l, ' ') + 1 : "");
        ay_paso = 3; t_ayuda = ahora();
    }
    else if (!strncmp(l, "INFORMEENVIADO", 14)) {
        ay_bien = ay_enviado = 1;
        copiar(ay_texto, sizeof ay_texto, l[14] ? l + 15 : "");
        ay_paso = 3; t_ayuda = ahora();
    }
    else if (!strcmp(l, "DESTINO")) hay_destino = 1;
    else if (!strncmp(l, "CIERRE ", 7)) { copiar(cierre_cuando, sizeof cierre_cuando, l + 7); if (!cierre) cierre = 1; }
    else if (!strncmp(l, "ARREGLADOS ", 11)) arreglados = atoi(l + 11);
    else if (!strncmp(l, "LOCAL ", 6)) { copiar(v_local, sizeof v_local, l + 6); primera = !strcmp(v_local, "?"); }
    else if (!strncmp(l, "REMOTO ", 7)) copiar(v_remoto, sizeof v_remoto, l + 7);
    else if (!strncmp(l, "NOVEDAD ", 8) && n_novedades < 10) copiar(novedades[n_novedades++], 200, l + 8);
    else if (!strncmp(l, "TAMANO ", 7)) tamano = atoll(l + 7);
    else if (!strcmp(l, "ALDIA")) cambiar(ALDIA);
    else if (!strcmp(l, "NUEVA")) cambiar(NUEVA);
    else if (!strcmp(l, "SINRED")) cambiar(SINRED);
    else if (!strcmp(l, "SINSERVIDOR")) { sin_servidor = 1; cambiar(SINRED); }
    else if (!strncmp(l, "TOPE ", 5)) { copiar(tope, sizeof tope, l + 5); cambiar(SINRED); }      /* se agotó la descarga del día */
    else if (!strcmp(l, "LISTO")) cambiar(LISTO);
    else if (!strncmp(l, "ERROR", 5)) { copiar(texto_error, sizeof texto_error, l[5] ? l + 6 : "error desconocido"); cambiar(FALLO); }
    else if (!strncmp(l, "PROGRESO ", 9)) {
        char *fin;
        long p = strtol(l + 9, &fin, 10);
        if (p >= 0 && p <= 100) progreso = (int)p;
        while (*fin == ' ') fin++;
        if (*fin) copiar(texto_progreso, sizeof texto_progreso, fin);
    }
}

static void motor_leer(void) {
    if (!motor_abierto()) return;
    for (;;) {
        int n = motor_bytes(motor_buf + motor_len, sizeof motor_buf - 1 - motor_len);
        if (n > 0) {
            motor_len += n;
            char *ini = motor_buf, *nl;
            while ((nl = memchr(ini, '\n', motor_buf + motor_len - ini))) {
                *nl = 0;
                motor_linea(ini);
                ini = nl + 1;
            }
            motor_len -= ini - motor_buf;
            memmove(motor_buf, ini, motor_len);
            if (motor_len == sizeof motor_buf - 1) motor_len = 0;   /* línea absurda: se descarta */
            continue;
        }
        if (n == 0) {   /* el motor terminó */
            motor_cerrar();
            if (estado == BUSCANDO) { copiar(texto_error, sizeof texto_error, "el motor terminó sin contestar"); cambiar(FALLO); }
            if (pf_paso == 2) { pf_bien = 0; copiar(pf_texto, sizeof pf_texto, "se cortó"); pf_paso = 3; }
            if (ay_paso == 2) { ay_bien = 0; copiar(ay_texto, sizeof ay_texto, "se cortó"); ay_paso = 3; t_ayuda = ahora(); }
            if (estado == ACTUALIZANDO) { copiar(texto_error, sizeof texto_error, reparando ? "la reparación se cortó" : "la actualización se cortó"); cambiar(FALLO); }
        }
        return;   /* EAGAIN: nada más por ahora */
    }
}

/* ------------------------------------------------------------------ dibujo */
static void *ren, *atlas;
static int W, H;
static double U;   /* 1 unidad = 1 px en 1080p */

static const Glifo *glifo(int estilo, unsigned cp) {
    for (size_t i = 0; i < sizeof GLIFOS / sizeof *GLIFOS; i++)
        if (GLIFOS[i].estilo == estilo && GLIFOS[i].cp == cp) return &GLIFOS[i];
    return cp == '?' ? NULL : glifo(estilo, '?');
}

static unsigned utf8(const char **s) {
    const unsigned char *p = (const unsigned char *)*s;
    unsigned c = *p++;
    if (c >= 0xF0 && p[0] && p[1] && p[2]) { c = ((c & 7) << 18) | ((p[0] & 63) << 12) | ((p[1] & 63) << 6) | (p[2] & 63); p += 3; }
    else if (c >= 0xE0 && p[0] && p[1]) { c = ((c & 15) << 12) | ((p[0] & 63) << 6) | (p[1] & 63); p += 2; }
    else if (c >= 0xC0 && p[0]) { c = ((c & 31) << 6) | (p[0] & 63); p += 1; }
    *s = (const char *)p;
    return c;
}

static double ancho_texto(const char *s, int estilo, double alto) {
    double esc = alto / FUENTE_TAM, x = 0;
    while (*s) { const Glifo *g = glifo(estilo, utf8(&s)); if (g) x += g->avance64 / 64.0 * esc; }
    return x;
}

/* alto = tamaño de letra en px de pantalla; y = línea de arriba del texto; alin: 0 izq, 1 centro, 2 der */
static void texto(const char *s, double x, double y, double alto, int estilo, uint32_t rgb, int alin, uint8_t alfa) {
    double esc = alto / FUENTE_TAM;
    if (alin == 1) x -= ancho_texto(s, estilo, alto) / 2;
    if (alin == 2) x -= ancho_texto(s, estilo, alto);
    S.SetTextureColorMod(atlas, rgb >> 16, (rgb >> 8) & 255, rgb & 255);
    S.SetTextureAlphaMod(atlas, alfa);
    double base = y + FUENTE_ASC * esc;
    while (*s) {
        const Glifo *g = glifo(estilo, utf8(&s));
        if (!g) continue;
        if (g->w && g->h) {
            Rect src = {g->x, g->y, g->w, g->h};
            Rect dst = {(int)(x + g->dx * esc), (int)(base + g->dy * esc), (int)(g->w * esc + 0.999), (int)(g->h * esc + 0.999)};
            S.RenderCopy(ren, atlas, &src, &dst);
        }
        x += g->avance64 / 64.0 * esc;
    }
}

static void caja(double x, double y, double w, double h, uint32_t rgb, uint8_t a) {
    Rect r = {(int)x, (int)y, (int)(w + 0.5), (int)(h + 0.5)};
    S.SetRenderDrawColor(ren, rgb >> 16, (rgb >> 8) & 255, rgb & 255, a);
    S.RenderFillRect(ren, &r);
}

static void circulo(double cx, double cy, double r, uint32_t rgb) {
    S.SetRenderDrawColor(ren, rgb >> 16, (rgb >> 8) & 255, rgb & 255, 255);
    for (int dy = (int)-r; dy <= (int)r; dy++) {
        double dx = r * r - dy * dy; dx = dx > 0 ? __builtin_sqrt(dx) : 0;
        Rect l = {(int)(cx - dx), (int)(cy + dy), (int)(2 * dx), 1};
        S.RenderFillRect(ren, &l);
    }
}

/* ------------------------------------------------------------------ ajustes gráficos */
enum { F_RESOL, F_CALIDAD, F_MSAA, F_VSYNC, F_LIMITE, F_PANTALLA, F_JUGABILIDAD, F_VELOCIDAD, F_INERCIA, N_FILAS };
static int aj_filas(void) { return jg.modo == J_PERSONALIZADO ? N_FILAS : jg.modo ? F_VELOCIDAD : F_JUGABILIDAD; }

static void agregar_resol(int w, int h) {
    if (w < 800 || h < 600 || n_resol >= 64) return;
    int k = 0;
    for (; k < n_resol; k++) {
        if (resol[k].w == w && resol[k].h == h) return;
        if (resol[k].w * resol[k].h > w * h) break;
    }
    memmove(resol + k + 1, resol + k, (n_resol - k) * sizeof *resol);
    resol[k].w = w; resol[k].h = h; n_resol++;
}

static void leer_pantalla(void *win) {
    Modo m;
    int d = S.GetWindowDisplayIndex(win);
    if (d < 0) d = 0;
    if (S.GetDesktopDisplayMode(d, &m) == 0) { pant_w = m.w; pant_h = m.h; }
    for (int k = 0, n = S.GetNumDisplayModes(d); k < n; k++)
        if (S.GetDisplayMode(d, k, &m) == 0 && m.w <= pant_w && m.h <= pant_h) agregar_resol(m.w, m.h);
    agregar_resol(pant_w, pant_h);
    const char *e = getenv("XDG_CURRENT_DESKTOP");
    en_gamescope = getenv("GAMESCOPE_WAYLAND_DISPLAY") != NULL || (e && !strcmp(e, "gamescope"));
}

/* mueve un valor dentro de una lista, sin dar la vuelta */
static int mover(const int *v, int n, int actual, int d) {
    int k = 0;
    while (k < n - 1 && v[k] != actual) k++;
    k += d;
    return v[k < 0 ? 0 : k >= n ? n - 1 : k];
}

static void ajuste_mover(int d) {
    static const int NIVELES[] = {0, 1, 2, 3}, MSAA[] = {0, 2, 4}, VSYNC[] = {0, 1, 2}, LIMITE[] = {0, 16, 33};
    switch (aj_fila) {
    case F_RESOL: {
        if (en_gamescope) { if (pant_w) aj.autom = 1; break; }     /* otra resolución que la de gamescope da el error E0001 */
        agregar_resol(aj_ini.w, aj_ini.h);
        int k = -1;                                                /* -1 = automática */
        if (!aj.autom) for (k = 0; k < n_resol - 1 && !(resol[k].w == aj.w && resol[k].h == aj.h); k++) {}
        k += d;
        if (k >= n_resol) break;
        aj.autom = k < 0;
        if (k >= 0) { aj.w = resol[k].w; aj.h = resol[k].h; }
        break;
    }
    case F_CALIDAD: aj.calidad = mover(NIVELES, 4, aj.calidad, d); break;
    case F_MSAA: aj.msaa = mover(MSAA, 3, aj.msaa, d); break;
    case F_VSYNC: aj.vsync = mover(VSYNC, 3, aj.vsync, d); break;                    /* 2 = la mitad de los Hz de la pantalla */
    case F_LIMITE: aj.limite = mover(LIMITE, 3, aj.limite, d); break;                /* SCREEN_SLEEP: milisegundos por cuadro */
    case F_PANTALLA: if (!en_gamescope) aj.completa = d > 0; break;
    case F_JUGABILIDAD: jg.modo += d; if (jg.modo < J_14) jg.modo = J_14; if (jg.modo > J_PERSONALIZADO) jg.modo = J_PERSONALIZADO; break;
    case F_VELOCIDAD: jg.vel += d; if (jg.vel < 0) jg.vel = 0; if (jg.vel > 4) jg.vel = 4; break;
    case F_INERCIA: jg.inercia = d > 0; break;
    }
}

/* la orden para el motor si hay algo que escribir */
static int ajustes_orden(char *dst, size_t n) {
    if (!aj_hay) return 0;
    if (aj.autom && pant_w) { aj.w = pant_w; aj.h = pant_h; }
    if (!memcmp(&aj, &aj_ini, sizeof aj)) return 0;
    snprintf(dst, n, "ajustes:%s:%d:%d:%d:%d:%d:%d:%d", aj.autom ? "auto" : "fijo", aj.w, aj.h, aj.calidad, aj.msaa, aj.vsync, aj.completa, aj.limite);
    return 1;
}

/* ---- texto en varios renglones: copia en dst lo que entra en ese ancho (corta en un espacio) y devuelve cuánto avanzó */
static size_t renglon(const char *t, double ancho, double tam, char *dst, size_t n) {
    size_t mejor = 0, i = 0;
    for (;; i++) {
        if (t[i] && t[i] != ' ') continue;
        if (i >= n) break;
        memcpy(dst, t, i); dst[i] = 0;
        if (mejor && ancho_texto(dst, 0, tam) > ancho) break;
        mejor = i;
        if (!t[i]) break;
    }
    if (!mejor) mejor = strlen(t) < n ? strlen(t) : n - 1;
    memcpy(dst, t, mejor); dst[mejor] = 0;
    while (t[mejor] == ' ') mejor++;
    return mejor;
}
static int renglones(const char *t, double ancho, double tam) {
    char d[200]; int k = 0;
    while (*t) { t += renglon(t, ancho, tam, d, sizeof d); k++; }
    return k;
}
static double novedades_alto(double ancho, double tam) {
    double a = 0;
    for (int i = 0; i < n_novedades; i++) a += renglones(novedades[i], ancho, tam) * tam * 1.25 + tam * 0.22;
    return a;
}

/* botón tipo "(A) Actualizar"; devuelve el ancho dibujado */
static double boton(double x, double y, const char *letra, uint32_t color, const char *rotulo) {
    double r = 26 * U;
    circulo(x + r, y + r, r, color);
    texto(letra, x + r, y + r - 19 * U, 36 * U, 1, 0xFFFFFF, 1, 255);
    texto(rotulo, x + 2 * r + 16 * U, y + r - 21 * U, 38 * U, 0, 0xFFFFFF, 0, 255);
    return 2 * r + 16 * U + ancho_texto(rotulo, 0, 38 * U);
}

static void fondo(void) {
    /* pasto oscuro a franjas */
    for (int i = 0; i < 12; i++)
        caja(0, H * i / 12.0, W, H / 12.0 + 1, i % 2 ? 0x0C2A18 : 0x0E3020, 255);
    caja(0, 0, W, H, 0x000000, 110);
    caja(W * 0.5 - 2 * U, 0, 4 * U, H, 0xFFFFFF, 14);   /* línea de mitad de cancha */
}

static void dibujar_ajustes(double cx, double by) {
    static const char *NOMBRE[] = {"Resolución", "Calidad", "Suavizado de bordes", "Sincronización vertical", "Límite de cuadros", "Pantalla", "Jugabilidad", "   Velocidad", "   Inercia"};
    static const char *VEL[] = {"La de FIFA 13", "La de FIFA 14", "Un poco más", "Rápida", "Muy rápida"};
    static const char *CALIDAD[] = {"Muy baja", "Baja", "Media", "Alta"};
    char v[N_FILAS][96];
    if (aj.autom) snprintf(v[F_RESOL], 96, "Automática (%d x %d)", pant_w, pant_h);
    else snprintf(v[F_RESOL], 96, "%d x %d", aj.w, aj.h);
    copiar(v[F_CALIDAD], 96, CALIDAD[aj.calidad & 3]);
    if (aj.msaa) snprintf(v[F_MSAA], 96, "%dx", aj.msaa); else copiar(v[F_MSAA], 96, "No");
    copiar(v[F_VSYNC], 96, aj.vsync == 2 ? "Sí, a la mitad" : aj.vsync ? "Sí" : "No");
    copiar(v[F_LIMITE], 96, aj.limite == 33 ? "30 por segundo" : aj.limite ? "60 por segundo" : "Sin límite");
    copiar(v[F_PANTALLA], 96, aj.completa ? "Completa" : "Ventana");
    copiar(v[F_JUGABILIDAD], 96, jg.modo == J_PERSONALIZADO ? "Personalizado" : jg.modo == J_RECOMENDADO ? "Recomendado" : "FIFA 14");
    copiar(v[F_VELOCIDAD], 96, VEL[jg.vel]);
    copiar(v[F_INERCIA], 96, jg.inercia ? "La de FIFA 14" : "Baja");
    double x = W * 0.18, w = W * 0.64, y = H * 0.30, alto = (aj_filas() > F_VELOCIDAD ? 60 : 74) * U;
    double dy = aj_filas() > F_VELOCIDAD ? 5 * U : 14 * U;
    for (int i = 0; i < aj_filas(); i++, y += alto) {
        int sel = i == aj_fila;
        if (sel) caja(x, y, w, alto - 8 * U, 0x27AE60, 120);
        texto(NOMBRE[i], x + 30 * U, y + dy, 38 * U, sel, 0xFFFFFF, 0, 255);
        texto(v[i], x + w - 290 * U, y + dy, 38 * U, sel, sel ? 0xFFFFFF : 0xB8D8C0, 1, 255);
        if (sel) {
            texto("«", x + w - 556 * U, y + dy - 4 * U, 42 * U, 1, 0xFFFFFF, 1, 255);
            texto("»", x + w - 24 * U, y + dy - 4 * U, 42 * U, 1, 0xFFFFFF, 1, 255);
        }
    }
    const char *nota = en_gamescope && (aj_fila == F_RESOL || aj_fila == F_PANTALLA)
        ? "En el modo juego, la resolución se cambia desde Steam: Propiedades, Resolución del juego"
        : aj_fila == F_VSYNC && aj.vsync == 2 ? "Para PCs lentas: 30 cuadros por segundo en una pantalla de 60 Hz"
        : aj_fila == F_VSYNC ? "Conviene dejarla en Sí: evita cortes en la imagen"
        : aj_fila == F_LIMITE ? "Si el juego va a los saltos, un límite puede ayudar"
        : aj_fila == F_JUGABILIDAD && jg.modo == J_RECOMENDADO ? "Más ágil: los jugadores arrancan y giran con menos inercia, y corren un poco más"
        : aj_fila == F_JUGABILIDAD && jg.modo == J_PERSONALIZADO ? "Elegí vos la velocidad y la inercia, acá abajo"
        : aj_fila == F_JUGABILIDAD ? "El movimiento de FIFA 14, como viene de fábrica"
        : aj_fila == F_VELOCIDAD ? "Cuánto corren los jugadores. Cuenta con la velocidad del juego en Normal"
        : aj_fila == F_INERCIA ? "Cuánto les cuesta arrancar y girar"
        : "Se aplica al abrir el juego";
    texto(nota, cx, y + 26 * U, 32 * U, 0, 0xB8D8C0, 1, 255);
    boton(cx - 100 * U, by, "A", 0x27AE60, "Listo");
}

static void dibujar_perfil(double cx, double by) {
    double x = W * 0.18, w = W * 0.64, y = H * 0.37, alto = 70 * U;
    if (pf_paso == 2) { texto("Un momento...", cx, H * 0.45, 52 * U, 0, 0xFFFFFF, 1, 255); return; }
    if (pf_paso == 3) {
        texto(pf_bien ? "¡Listo!" : "No se pudo", cx, H * 0.40, 60 * U, 1, pf_bien ? 0x7CE38B : 0xF5866B, 1, 255);
        texto(pf_texto, cx, H * 0.40 + 100 * U, 38 * U, 0, 0xFFFFFF, 1, 255);
        boton(cx - 120 * U, by, "A", 0x27AE60, "Seguir");
        return;
    }
    if (pf_paso == 1) {
        texto(pf_fila < n_copias ? "¿Volver a este perfil?" : "¿Empezar con un perfil nuevo?", cx, H * 0.36, 56 * U, 1, 0xFFFFFF, 1, 255);
        if (pf_fila < n_copias) texto(copias[pf_fila].texto, cx, H * 0.36 + 90 * U, 38 * U, 0, 0x7CE38B, 1, 255);
        else texto("Vas a tener que elegir de nuevo los controles y las opciones", cx, H * 0.36 + 90 * U, 38 * U, 0, 0xF5C26B, 1, 255);
        texto("El perfil que tenés ahora no se borra: queda guardado aparte.", cx, H * 0.36 + 170 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
        texto("Las carreras y los torneos no se tocan.", cx, H * 0.36 + 220 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
        boton(cx - 220 * U, by, "A", 0x27AE60, "Sí");
        boton(cx + 60 * U, by, "X", 0x2E6FD0, "No");
        return;
    }
    texto(pf_roto ? "Tu perfil está dañado. Elegí con cuál seguir:" : pf_falta ? "No hay ningún perfil en el juego. Podés recuperar uno:" : "Tu perfil está bien. Si el juego dice que está dañado, elegí:",
          cx, H * 0.305, 36 * U, 0, pf_roto ? 0xF5C26B : 0xB8D8C0, 1, 255);
    for (int i = 0; i <= n_copias; i++, y += alto) {
        int sel = i == pf_fila;
        if (sel) caja(x, y, w, alto - 8 * U, 0x27AE60, 120);
        texto(i < n_copias ? "Volver a" : "Empezar con un perfil nuevo", x + 30 * U, y + 9 * U, 36 * U, sel, 0xFFFFFF, 0, 255);
        if (i < n_copias) texto(copias[i].texto, x + 210 * U, y + 9 * U, 36 * U, sel, 0xFFFFFF, 0, 255);
    }
    boton(cx - 260 * U, by, "A", 0x27AE60, "Elegir");
    boton(cx + 40 * U, by, "X", 0x2E6FD0, "Volver");
}

/* fila 0 = volver a la versión nueva, si están puestos los datos de una vieja; después, una por versión con partidas esperando */
static int pt_filas(void) { return n_viejas + pt_vieja; }

static void dibujar_partidas(double cx, double by) {
    double x = W * 0.18, w = W * 0.64, y = H * 0.37, alto = 70 * U;
    char l[260];
    if (pt_paso == 2) { texto("Un momento...", cx, H * 0.45, 52 * U, 0, 0xFFFFFF, 1, 255); return; }
    if (pt_paso == 3) {
        texto(pt_bien ? "¡Listo!" : "No se pudo", cx, H * 0.40, 60 * U, 1, pt_bien ? 0x7CE38B : 0xF5866B, 1, 255);
        texto(pt_texto, cx, H * 0.40 + 100 * U, 38 * U, 0, 0xFFFFFF, 1, 255);
        boton(cx - 120 * U, by, "A", 0x27AE60, "Seguir");
        return;
    }
    if (pt_paso == 1) {
        int i = pt_fila - pt_vieja;
        if (i < 0) copiar(l, sizeof l, "¿Volver a la versión nueva?");
        else snprintf(l, sizeof l, "¿Seguir las partidas de la %s?", viejas[i].version);
        texto(l, cx, H * 0.36, 56 * U, 1, 0xFFFFFF, 1, 255);
        texto(i < 0 ? "Vuelven los equipos y planteles de ahora" : viejas[i].nombres, cx, H * 0.36 + 90 * U, 36 * U, 0, 0x7CE38B, 1, 255);
        texto(i < 0 ? "Las partidas de la versión vieja quedan guardadas para cuando quieras." : "Todo el juego queda con los equipos y planteles de esa versión hasta que vuelvas a la nueva.",
              cx, H * 0.36 + 170 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
        texto("No se borra ninguna partida.", cx, H * 0.36 + 220 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
        boton(cx - 220 * U, by, "A", 0x27AE60, "Sí");
        boton(cx + 60 * U, by, "X", 0x2E6FD0, "No");
        return;
    }
    texto("Torneos y carreras que empezaste antes de actualizar. Elegí cuáles seguir:", cx, H * 0.305, 36 * U, 0, 0xB8D8C0, 1, 255);
    int n = pt_filas(), desde = pt_fila < PT_FILAS ? 0 : pt_fila - PT_FILAS + 1;
    for (int k = desde; k < n && k < desde + PT_FILAS; k++, y += alto) {
        int sel = k == pt_fila, i = k - pt_vieja;
        if (sel) caja(x, y, w, alto - 8 * U, 0x27AE60, 120);
        if (i < 0) snprintf(l, sizeof l, "Volver a la versión nueva (ahora: %s)", pt_version);
        else snprintf(l, sizeof l, "%s: %d %s (%.40s%s)", viejas[i].version, viejas[i].n, viejas[i].n == 1 ? "partida" : "partidas", viejas[i].nombres, strlen(viejas[i].nombres) > 40 ? "..." : "");
        texto(l, x + 30 * U, y + 9 * U, 36 * U, sel, 0xFFFFFF, 0, 255);
    }
    boton(cx - 260 * U, by, "A", 0x27AE60, "Elegir");
    boton(cx + 40 * U, by, "X", 0x2E6FD0, "Volver");
}

static int ayuda_se_puede(void) { return !motor_abierto() && estado != BUSCANDO && estado != ACTUALIZANDO && estado != LISTO; }

/* las opciones que tienen sentido ahora: si todavía no se instaló, solo el informe */
static int ayuda_filas(int *v) {      /* reparar baja de nuevo lo dañado: sin servidor no se puede */
    int n = 0;
    if (pf_hay && !primera) v[n++] = AY_PERFIL;
    if (pt_filas() && !primera) v[n++] = AY_PARTIDAS;
    if (!primera && !sin_servidor) v[n++] = AY_REPARAR;
    v[n++] = AY_INFORME;
    return n;
}

/* dos opciones: se elige con la cruz o la palanca y se confirma con A */
static void dos_opciones(double cx, double by, const char *a, const char *b, int cual) {
    const char *opc[] = {a, b};
    double wo[2] = {ancho_texto(a, 0, 38 * U) + 150 * U, ancho_texto(b, 0, 38 * U) + 150 * U};
    double xo = cx - (wo[0] + 40 * U + wo[1]) / 2;
    for (int i = 0; i < 2; xo += wo[i++] + 40 * U) {
        caja(xo, by - 14 * U, wo[i], 80 * U, i == cual ? 0x27AE60 : 0xFFFFFF, i == cual ? 150 : 26);
        if (i == cual) boton(xo + 36 * U, by, "A", 0x1B7A43, opc[i]);
        else texto(opc[i], xo + wo[i] / 2, by + 5 * U, 38 * U, 0, 0xDDEEDD, 1, 255);
    }
}

static void dibujar_ayuda(double cx, double by) {
    static const char *NOMBRE[] = {"Perfil del juego", "Partidas de otra versión", "Reparar el parche", "Armar un informe de errores"};
    static const char *NOTA[] = {"Si el juego dice que tu perfil está dañado", "Para seguir un torneo o una carrera de antes de actualizar", "Si algo se ve mal, falta o el juego se cierra solo",
                                 "Un archivo para mandarle a quien te pasó el parche"};
    if (ay_paso == 1) {
        texto("¿Reparar el parche?", cx, H * 0.36, 56 * U, 1, 0xFFFFFF, 1, 255);
        texto("Revisa todos los archivos del parche y vuelve a bajar los que estén dañados.", cx, H * 0.36 + 100 * U, 36 * U, 0, 0xFFFFFF, 1, 255);
        texto("Puede tardar varios minutos. Las carreras, los torneos y el perfil no se tocan.", cx, H * 0.36 + 160 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
        if (v_remoto[0] && strcmp(v_remoto, v_local))
            texto("De paso, te deja la última versión.", cx, H * 0.36 + 212 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
        boton(cx - 220 * U, by, "A", 0x27AE60, "Sí");
        boton(cx + 60 * U, by, "X", 0x2E6FD0, "No");
        return;
    }
    if (ay_paso == 4) {
        char l[160];
        if (ay_solo) snprintf(l, sizeof l, "El juego se cerró solo el %s", cierre_cuando);
        else copiar(l, sizeof l, "Informe de errores");
        texto(l, cx, H * 0.34, 54 * U, 1, 0xFFFFFF, 1, 255);
        texto(hay_destino ? "¿Querés enviar el informe del error?" : "¿Querés armar un informe para mandarle a quien te pasó el parche?", cx, H * 0.34 + 96 * U, 42 * U, 0, 0x7CE38B, 1, 255);
        texto("Lleva los registros, el volcado del cierre, tus gráficos y el sistema, placa y memoria de la PC.", cx, H * 0.34 + 180 * U, 34 * U, 0, 0xFFFFFF, 1, 255);
        texto(hay_destino ? "Se tapan tu usuario, tus perfiles y las llaves. Solo se envía si elegís Enviar." : "Se tapan tu usuario, tus perfiles y las llaves. Queda en el Escritorio.", cx, H * 0.34 + 230 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
        if (ay_solo) {
            int quedan = ESPERA_PREGUNTA - (int)(ahora() - t_ayuda);
            snprintf(l, sizeof l, "Si no elegís nada, no se envía y sigue solo en %d", quedan < 1 ? 1 : quedan);
            texto(l, cx, H * 0.34 + 300 * U, 32 * U, 0, 0x9BB5A0, 1, 255);
        }
        dos_opciones(cx, by, ay_solo ? "Ahora no" : "Guardar en el Escritorio", hay_destino ? "Enviar" : "Armar el informe", ay_envia);
        return;
    }
    if (ay_paso == 2 || ay_paso == 5) {
        texto(hay_destino && ay_envia ? "Enviando el informe..." : "Armando el informe...", cx, H * 0.45, 52 * U, 0, 0xFFFFFF, 1, 255);
        return;
    }
    if (ay_paso == 3) {
        texto(ay_enviado ? "¡Gracias! Se envió el informe" : ay_bien ? "¡Listo! Ya está el informe" : "No se pudo armar el informe", cx, H * 0.36, 56 * U, 1, ay_bien ? 0x7CE38B : 0xF5866B, 1, 255);
        texto(ay_texto, cx, H * 0.36 + 100 * U, 40 * U, 0, 0xFFFFFF, 1, 255);
        if (ay_bien && !ay_enviado) {
            texto("Mandale ese archivo a quien te pasó el parche y contale qué estabas haciendo.", cx, H * 0.36 + 180 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
            texto("No lleva tu nombre de usuario ni contraseñas.", cx, H * 0.36 + 230 * U, 34 * U, 0, 0xB8D8C0, 1, 255);
        }
        boton(cx - 120 * U, by, "A", 0x27AE60, "Seguir");
        return;
    }
    int v[AY_N], n = ayuda_filas(v);
    double x = W * 0.18, w = W * 0.64, y = H * 0.33, alto = 130 * U;
    for (int i = 0; i < n; i++, y += alto) {
        int sel = i == ay_fila;
        if (sel) caja(x, y, w, alto - 12 * U, 0x27AE60, 120);
        texto(NOMBRE[v[i]], x + 30 * U, y + 12 * U, 42 * U, sel, 0xFFFFFF, 0, 255);
        texto(NOTA[v[i]], x + 30 * U, y + 66 * U, 32 * U, 0, sel ? 0xFFFFFF : 0xB8D8C0, 0, 255);
    }
    boton(cx - 260 * U, by, "A", 0x27AE60, "Elegir");
    boton(cx + 40 * U, by, "X", 0x2E6FD0, "Volver");
}

/* segundos en la portada antes de abrir el juego solo: más si hay algo para leer */
static double espera(void) { return primera ? 8 : pf_roto ? 20 : pt_filas() ? 7 : 3; }

static void dibujar(void) {
    S.GetRendererOutputSize(ren, &W, &H);
    U = H / 1080.0;
    if (W / 1920.0 < U) U = W / 1920.0;
    double cx = W / 2.0, t = ahora() - t_estado;
    char linea[256];
    fondo();
    texto("FIFA 14 Históricos", cx, H * 0.12, 92 * U, 1, 0xFFFFFF, 1, 255);
    if (primera) linea[0] = 0;
    else snprintf(linea, sizeof linea, "Versión instalada: %s", strcmp(v_local, "?") ? v_local : "sin registrar");
    if (!en_ajustes && !en_perfil && !en_partidas && !en_ayuda) texto(linea, cx, H * 0.12 + 120 * U, 36 * U, 0, 0xB8D8C0, 1, 255);
    double y = H * 0.40;
    double by = H - 140 * U;
    if (en_ajustes) { texto("Ajustes", cx, H * 0.12 + 122 * U, 52 * U, 1, 0x7CE38B, 1, 255); dibujar_ajustes(cx, by); S.RenderPresent(ren); return; }
    if (en_perfil) { texto("Perfil", cx, H * 0.12 + 122 * U, 52 * U, 1, 0x7CE38B, 1, 255); dibujar_perfil(cx, by); S.RenderPresent(ren); return; }
    if (en_partidas) { texto("Partidas", cx, H * 0.12 + 122 * U, 52 * U, 1, 0x7CE38B, 1, 255); dibujar_partidas(cx, by); S.RenderPresent(ren); return; }
    if (en_ayuda) { texto("Ayuda", cx, H * 0.12 + 122 * U, 52 * U, 1, 0x7CE38B, 1, 255); dibujar_ayuda(cx, by); S.RenderPresent(ren); return; }
    if (ayuda_se_puede()) boton(W - 330 * U, 110 * U, "X", 0x2E6FD0, "Ayuda");
    if (pf_roto && ayuda_se_puede())
        texto("Tu perfil del juego está dañado: apretá X para arreglarlo", cx, by - 90 * U, 40 * U, 1, 0xF5C26B, 1, 255);
    else if (pt_filas() && ayuda_se_puede()) {
        if (pt_vieja) snprintf(linea, sizeof linea, "Estás jugando con los equipos de la %s: apretá X para volver a la nueva", pt_version);
        else copiar(linea, sizeof linea, "Tenés partidas de una versión anterior: apretá X para seguirlas");
        texto(linea, cx, by - 90 * U, 36 * U, pt_vieja, pt_vieja ? 0xF5C26B : 0xB8D8C0, 1, 255);
    }
    if (aj_hay && estado != ACTUALIZANDO && estado != LISTO)
        boton(W - 330 * U, 40 * U, "Y", 0xD4A017, "Ajustes");
    switch (estado) {
    case BUSCANDO: {
        int puntos = (int)(t * 3) % 4;
        snprintf(linea, sizeof linea, "Buscando actualizaciones%.*s", puntos, "...");
        texto(linea, cx - ancho_texto("Buscando actualizaciones...", 0, 52 * U) / 2, y, 52 * U, 0, 0xFFFFFF, 0, 255);
        boton(cx - 160 * U, by, "A", 0x27AE60, "Jugar ya");
        break;
    }
    case ALDIA: case SINRED: {
        int quedan = (int)espera() - (int)t; if (quedan < 1) quedan = 1;
        texto(estado == ALDIA ? "Tenés la última versión" : sin_servidor ? primera ? "Todavía no hay de dónde bajar el parche" : "Listo para jugar" : tope[0] ? primera ? "Se agotó la descarga gratis de hoy" : "Hoy no se pueden buscar actualizaciones"
              : primera ? "Sin conexión: hace falta internet para instalar" : "Sin conexión: se abre la versión que tenés",
              cx, y, 56 * U, 1, estado == ALDIA || (sin_servidor && !primera) ? 0x7CE38B : 0xF5C26B, 1, 255);
        if (primera && sin_servidor) copiar(linea, sizeof linea, "Falta configurar el servidor de descargas");
        else if (primera && tope[0]) snprintf(linea, sizeof linea, "Volvé a abrirlo después de las %s", tope);
        else if (primera) copiar(linea, sizeof linea, "Volvé a abrirlo cuando tengas conexión");
        else if (pf_roto) copiar(linea, sizeof linea, "");
        else snprintf(linea, sizeof linea, "El juego arranca en %d...", quedan);
        texto(linea, cx, y + 100 * U, 42 * U, 0, 0xFFFFFF, 1, 220);
        boton(cx - 160 * U, by, "A", 0x27AE60, primera ? "Cerrar" : "Jugar ahora");
        break;
    }
    case NUEVA: {
        snprintf(linea, sizeof linea, "Hay una versión nueva: %s", v_remoto);
        texto(linea, cx, H * 0.30, 60 * U, 1, 0x7CE38B, 1, 255);
        if (tamano >= 0) {
            if (tamano < 1 << 20) snprintf(linea, sizeof linea, "Descarga: menos de 1 MB");
            else if (tamano < 1LL << 30) snprintf(linea, sizeof linea, "Descarga: %lld MB", tamano >> 20);
            else snprintf(linea, sizeof linea, "Descarga: %.1f GB", tamano / (double)(1LL << 30));
            texto(linea, cx, H * 0.30 + 84 * U, 36 * U, 0, 0xB8D8C0, 1, 255);
        }
        double ny = H * 0.30 + 170 * U;
        if (n_novedades) texto("Qué trae:", W * 0.22, ny, 40 * U, 1, 0xFFFFFF, 0, 255);
        /* las largas siguen en otro renglón; si no entran todas, la letra se achica */
        double nx = W * 0.22 + 40 * U, nw = W * 0.92 - nx, tam = 38 * U;
        while (tam > 24 * U && novedades_alto(nw, tam) > by - 30 * U - ny - 56 * U) tam -= U;
        ny += 56 * U;
        for (int i = 0; i < n_novedades; i++) {
            const char *r = novedades[i];
            char ren1[200];
            double alto = renglones(r, nw, tam) * tam * 1.25 + tam * 0.22;
            if (ny + alto > by - 20 * U) break;
            texto("•", W * 0.22, ny, tam, 0, 0x7CE38B, 0, 255);
            for (; *r; ny += tam * 1.25) { r += renglon(r, nw, tam, ren1, sizeof ren1); texto(ren1, nx, ny, tam, 0, 0xFFFFFF, 0, 255); }
            ny += tam * 0.22;
        }
        /* dos opciones: se elige con la cruz o la palanca y se confirma con A */
        dos_opciones(cx, by, "Actualizar", "Jugar sin actualizar", opcion);
        break;
    }
    case ACTUALIZANDO: {
        if (reparando) copiar(linea, sizeof linea, "Reparando el parche");
        else snprintf(linea, sizeof linea, primera ? "Instalando el parche" : "Actualizando a %s", v_remoto);
        texto(linea, cx, y - 40 * U, 56 * U, 1, 0xFFFFFF, 1, 255);
        double bw = W * 0.6, bh = 34 * U, bx = cx - bw / 2, byy = y + 70 * U;
        caja(bx, byy, bw, bh, 0xFFFFFF, 40);
        caja(bx, byy, bw * progreso / 100.0, bh, 0x27AE60, 255);
        snprintf(linea, sizeof linea, "%s  %d %%", texto_progreso, progreso);
        texto(linea, cx, byy + 60 * U, 36 * U, 0, 0xDDEEDD, 1, 255);
        texto(primera ? "La primera vez baja el parche entero. Podés dejarlo solo: cuando termina, abre el juego." : "No apagues la PC: tarda un poco", cx, by + 6 * U, 32 * U, 0, 0x9BB5A0, 1, 255);
        break;
    }
    case LISTO:
        if (!reparando) snprintf(linea, sizeof linea, "¡Listo! Ya tenés la %s", v_remoto[0] ? v_remoto : v_local);
        else if (!arreglados) copiar(linea, sizeof linea, "Revisado: los archivos del parche están bien");
        else snprintf(linea, sizeof linea, arreglados == 1 ? "¡Listo! Se arregló 1 archivo" : "¡Listo! Se arreglaron %d archivos", arreglados);
        texto(linea, cx, y, 60 * U, 1, 0x7CE38B, 1, 255);
        texto("Abriendo el juego...", cx, y + 100 * U, 42 * U, 0, 0xFFFFFF, 1, 220);
        break;
    case FALLO:
        texto(primera ? "No se pudo instalar" : reparando ? "No se pudo reparar" : "No se pudo actualizar", cx, y - 20 * U, 60 * U, 1, 0xF5866B, 1, 255);
        texto(texto_error, cx, y + 80 * U, 34 * U, 0, 0xFFFFFF, 1, 230);
        texto(primera ? "Volvé a abrir FIFA 14 Históricos para probar de nuevo: sigue desde donde quedó."
                      : "Se abre la versión que tenés. Probá de nuevo la próxima vez.", cx, y + 140 * U, 34 * U, 0, 0xB8D8C0, 1, 230);
        boton(cx - 160 * U, by, "A", 0x27AE60, primera ? "Cerrar" : "Jugar");
        break;
    }
    S.RenderPresent(ren);
}

/* ------------------------------------------------------------------ main */
enum { NADA, ACEPTAR, VOLVER, GRAFICOS, AYUDA, ARRIBA, ABAJO, IZQUIERDA, DERECHA };

static int boton_de_evento(const Evento *e) {
    switch (e->type) {
    case EV_CBUTTONDOWN: {
        uint8_t b = e->raw[12];
        if (b == 0 || b == 6) return ACEPTAR;            /* A, Start */
        if (b == 1 || b == 4) return VOLVER;             /* B, Back */
        if (b == 2) return AYUDA;                        /* X */
        if (b == 3) return GRAFICOS;                     /* Y */
        if (b >= 11 && b <= 14) return ARRIBA + b - 11;  /* cruz: arriba, abajo, izquierda, derecha */
        return NADA;
    }
    case EV_CAXIS: {                                     /* palanca izquierda: un paso por empujón */
        static int empujada[2];
        uint8_t eje = e->raw[12]; int16_t val; memcpy(&val, e->raw + 16, 2);
        if (eje > 1) return NADA;
        if (val > -12000 && val < 12000) empujada[eje] = 0;
        if (empujada[eje] || (val > -20000 && val < 20000)) return NADA;
        empujada[eje] = 1;
        return eje ? (val < 0 ? ARRIBA : ABAJO) : (val < 0 ? IZQUIERDA : DERECHA);
    }
    case EV_JOYHAT:                                      /* cruz de un mando sin mapeo */
        if (hay_controller) return NADA;
        switch (e->raw[13]) { case 1: return ARRIBA; case 2: return DERECHA; case 4: return ABAJO; case 8: return IZQUIERDA; }
        return NADA;
    case EV_KEYDOWN: {
        int32_t sym; memcpy(&sym, e->raw + 20, 4);
        if (sym == 13 || sym == 32 || sym == 0x40000058) return ACEPTAR;   /* Enter, espacio, Enter del teclado numérico */
        if (sym == 'g' || sym == 'y') return GRAFICOS;
        if (sym == 'p' || sym == 'x' || sym == 'h') return AYUDA;
        if (sym == 0x40000052) return ARRIBA;
        if (sym == 0x40000051) return ABAJO;
        if (sym == 0x40000050) return IZQUIERDA;
        if (sym == 0x4000004F) return DERECHA;
        if (sym == 27 || sym == 8) return VOLVER;                          /* Esc, Retroceso */
        return NADA;
    }
    default:
        return NADA;
    }
}

static int launcher(int argc, char **argv) {
    int ventana = 0, i = 1;
    for (; i < argc; i++) {
        if (!strcmp(argv[i], "--ventana")) ventana = 1;
        else if (!strcmp(argv[i], "--")) { i++; break; }
        else break;
    }
#ifndef _WIN32
    if (i >= argc) { fprintf(stderr, "uso: fifa14-launcher [--ventana] -- <motor...>\n"); return 0; }
    motor_cmd = argv + i; motor_n = argc - i;
    signal(SIGPIPE, SIG_IGN);
#endif

#ifndef _WIN32
    setenv("SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD", "1", 1);     /* los mandos del modo juego: SDL los ignora si no */
    setenv("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1", 1);
#endif
    if (!cargar_sdl()) { fprintf(stderr, "launcher: sin SDL2, se abre el juego directamente\n"); return 0; }
    S.SetHint("SDL_RENDER_SCALE_QUALITY", "1");
    S.SetHint("SDL_WINDOWS_DPI_AWARENESS", "permonitorv2");
    S.SetHint("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1");
    S.SetHint("SDL_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR", "0");
    if (S.Init(INIT_VIDEO | INIT_JOYSTICK | INIT_GAMECONTROLLER | INIT_EVENTS) != 0) {
        fprintf(stderr, "launcher: SDL_Init: %s\n", S.GetError()); return 0;
    }
    void *win = S.CreateWindow("FIFA 14 Históricos", WINPOS_CENTRADO, WINPOS_CENTRADO, 1280, 720,
                               (ventana ? WIN_RESIZABLE : WIN_FULLSCREEN_DESKTOP) | WIN_ALLOW_HIGHDPI);
    if (!win) { fprintf(stderr, "launcher: ventana: %s\n", S.GetError()); S.Quit(); return 0; }
    ren = S.CreateRenderer(win, -1, REND_ACCELERATED | REND_VSYNC);
    if (!ren) ren = S.CreateRenderer(win, -1, 0);
    if (!ren) { fprintf(stderr, "launcher: renderer: %s\n", S.GetError()); S.Quit(); return 0; }
    S.SetRenderDrawBlendMode(ren, BLEND);
    S.ShowCursor(0);
    atlas = S.CreateTexture(ren, PIXEL_ARGB8888, 0, ATLAS_W, ATLAS_H);
    uint32_t *px = malloc((size_t)ATLAS_W * ATLAS_H * 4);
    for (size_t k = 0; k < (size_t)ATLAS_W * ATLAS_H; k++) px[k] = ((uint32_t)ATLAS[k] << 24) | 0xFFFFFFu;
    S.UpdateTexture(atlas, NULL, px, ATLAS_W * 4);
    free(px);
    S.SetTextureBlendMode(atlas, BLEND);

    leer_pantalla(win);
    for (int j = 0; j < S.NumJoysticks(); j++) {
        if (S.IsGameController(j)) { if (S.GameControllerOpen(j)) hay_controller = 1; }
        else S.JoystickOpen(j);
    }
    fprintf(stderr, "launcher: %d mandos al abrir, pantalla %dx%d\n", S.NumJoysticks(), pant_w, pant_h);

    cambiar(BUSCANDO);
    motor_lanzar("comprobar");
    int salir = 0, con_mando = 0;
    while (!salir) {
        Evento e;
        while (S.PollEvent(&e)) {
            if (e.type == EV_QUIT) salir = 1;
            if (e.type == EV_CADDED) { int idx = (int)ev_u32(&e, 8); if (S.IsGameController(idx) && S.GameControllerOpen(idx)) hay_controller = 1; }
            if (e.type == EV_JOYADDED) { int idx = (int)ev_u32(&e, 8); if (!S.IsGameController(idx)) S.JoystickOpen(idx); }
            int b = boton_de_evento(&e);
            if (e.type == EV_JOYBUTTONDOWN && !hay_controller) {
                /* mando sin mapeo de SDL (con mapeo llegan los dos eventos: se usa el de GameController) */
                uint8_t jb = e.raw[12];
                b = jb == 0 ? ACEPTAR : jb == 1 ? VOLVER : jb == 2 ? AYUDA : jb == 3 ? GRAFICOS : NADA;
            }
            if (b == NADA) continue;
            if (e.type != EV_KEYDOWN) {       /* con Steam abierto llegan el mando real y su copia virtual: vale uno solo */
                static int ult_b; static uint32_t ult_mando; static double ult_t;
                uint32_t mando = ev_u32(&e, 8);
                double tt = ahora();
                if (b == ult_b && mando != ult_mando && tt - ult_t < 0.08) continue;
                ult_b = b; ult_mando = mando; ult_t = tt;
            }
            if (en_ajustes) {
                if (b == ARRIBA && aj_fila > 0) aj_fila--;
                else if (b == ABAJO && aj_fila < aj_filas() - 1) aj_fila++;
                else if (b == IZQUIERDA || b == DERECHA) ajuste_mover(b == DERECHA ? 1 : -1);
                else if (b == VOLVER || b == GRAFICOS || b == ACEPTAR) { en_ajustes = 0; t_estado = ahora(); }
                continue;
            }
            if (en_perfil) {
                if (pf_paso == 0) {
                    if (b == ARRIBA && pf_fila > 0) pf_fila--;
                    else if (b == ABAJO && pf_fila < n_copias) pf_fila++;
                    else if (b == ACEPTAR) pf_paso = 1;
                    else if (b == VOLVER || b == AYUDA) { en_perfil = 0; en_ayuda = 1; }
                } else if (pf_paso == 1) {
                    if (b == VOLVER || b == AYUDA) pf_paso = 0;
                    else if (b == ACEPTAR) {
                        char o[64];
                        if (pf_fila < n_copias) snprintf(o, sizeof o, "perfil:volver:%s", copias[pf_fila].id);
                        else copiar(o, sizeof o, "perfil:nuevo");
                        pf_paso = 2;
                        motor_lanzar(o);
                    }
                } else if (pf_paso == 3 && !motor_abierto() && (b == ACEPTAR || b == VOLVER)) { en_perfil = pf_paso = 0; t_estado = ahora(); }
                continue;
            }
            if (en_partidas) {
                if (pt_paso == 0) {
                    if (b == ARRIBA && pt_fila > 0) pt_fila--;
                    else if (b == ABAJO && pt_fila < pt_filas() - 1) pt_fila++;
                    else if (b == ACEPTAR && pt_filas()) pt_paso = 1;
                    else if (b == VOLVER || b == AYUDA) { en_partidas = 0; en_ayuda = 1; }
                } else if (pt_paso == 1) {
                    if (b == VOLVER || b == AYUDA) pt_paso = 0;
                    else if (b == ACEPTAR) {
                        char o[100];
                        if (pt_fila < pt_vieja) copiar(o, sizeof o, "partidas:nueva");
                        else snprintf(o, sizeof o, "partidas:usar:%s", viejas[pt_fila - pt_vieja].id);
                        pt_paso = 2;
                        motor_lanzar(o);
                    }
                } else if (pt_paso == 3 && !motor_abierto() && (b == ACEPTAR || b == VOLVER)) { en_partidas = pt_paso = pt_fila = 0; t_estado = ahora(); }
                continue;
            }
            if (en_ayuda) {
                int v[AY_N], n = ayuda_filas(v);
                if (ay_paso == 0) {
                    if (b == ARRIBA && ay_fila > 0) ay_fila--;
                    else if (b == ABAJO && ay_fila < n - 1) ay_fila++;
                    else if (b == VOLVER || b == AYUDA) { en_ayuda = 0; t_estado = ahora(); }
                    else if (b == ACEPTAR && v[ay_fila] == AY_PERFIL) { en_ayuda = 0; en_perfil = 1; pf_paso = pf_fila = 0; }
                    else if (b == ACEPTAR && v[ay_fila] == AY_PARTIDAS) { en_ayuda = 0; en_partidas = 1; pt_paso = pt_fila = 0; }
                    else if (b == ACEPTAR && v[ay_fila] == AY_REPARAR) ay_paso = 1;
                    else if (b == ACEPTAR && hay_destino) { ay_paso = 4; ay_solo = ay_envia = 0; t_ayuda = ahora(); }
                    else if (b == ACEPTAR) { ay_paso = 5; ay_solo = ay_envia = 0; }
                } else if (ay_paso == 1) {
                    if (b == VOLVER || b == AYUDA) ay_paso = 0;
                    else if (b == ACEPTAR) {
                        en_ayuda = ay_paso = progreso = arreglados = 0; reparando = 1;
                        copiar(texto_progreso, sizeof texto_progreso, "Preparando...");
                        cambiar(ACTUALIZANDO); motor_lanzar("reparar");
                    }
                } else if (ay_paso == 4) {
                    if (b == IZQUIERDA || b == DERECHA) { ay_envia = b == DERECHA; if (ay_solo) t_ayuda = ahora(); }
                    else if (ahora() - t_ayuda < 0.5) continue;       /* la A con la que se abrió el juego */
                    else if (!ay_solo && (b == VOLVER || b == AYUDA)) ay_paso = 0;
                    else if (b == VOLVER || b == AYUDA || (b == ACEPTAR && ay_solo && !ay_envia)) { en_ayuda = ay_paso = 0; cierre_visto = 1; t_estado = ahora(); }
                    else if (b == ACEPTAR) ay_paso = 5;
                } else if (ay_paso == 3 && !motor_abierto() && (b == ACEPTAR || b == VOLVER)) { en_ayuda = ay_paso = 0; t_estado = ahora(); }
                continue;
            }
            if (b == AYUDA && ayuda_se_puede()) {      /* con el perfil roto, derecho a arreglarlo */
                ay_paso = ay_fila = pf_paso = pf_fila = 0;
                if (pf_roto) en_perfil = 1; else en_ayuda = 1;
                continue;
            }
            if (b == GRAFICOS && aj_hay && estado != ACTUALIZANDO && estado != LISTO) { en_ajustes = 1; continue; }
            if (estado == NUEVA && (b == IZQUIERDA || b == DERECHA)) { opcion = b == DERECHA; continue; }
            /* para jugar, siempre A: B es "atrás" en Steam y, al cerrarse el launcher, sacaba del juego. Esc sigue sirviendo con teclado */
            if (b == VOLVER && e.type != EV_KEYDOWN) continue;
            if (b != ACEPTAR && b != VOLVER) continue;
            con_mando = e.type != EV_KEYDOWN;
            if (ahora() - t_estado < 0.5) continue;       /* la A con la que se abrió el juego, o una apretada justo cuando cambió la pantalla */
            switch (estado) {
            case BUSCANDO: case ALDIA: case SINRED: case FALLO: case LISTO: salir = 1; break;
            case NUEVA:
                if (b == ACEPTAR && !opcion) { progreso = reparando = 0; copiar(texto_progreso, sizeof texto_progreso, "Preparando..."); cambiar(ACTUALIZANDO); motor_lanzar("actualizar"); }
                else salir = 1;
                break;
            case ACTUALIZANDO: break;   /* no se corta a mitad de camino */
            }
        }
        motor_leer();
        if (cierre == 1 && !salir && !en_ajustes && !en_perfil && !en_partidas && !en_ayuda && estado != ACTUALIZANDO && estado != LISTO) {
            cierre = 2; en_ayuda = ay_solo = 1; ay_paso = 4; ay_envia = 0; t_ayuda = ahora();       /* el juego terminó mal la última vez: se pregunta una sola vez */
        }
        if (en_ayuda && ay_paso == 5 && !motor_abierto()) { ay_paso = 2; ay_enviado = 0; motor_lanzar(hay_destino && ay_envia ? "informe:enviar" : "informe"); }
        if (en_ayuda && ay_solo && ((ay_paso == 4 && ahora() - t_ayuda > ESPERA_PREGUNTA) || (ay_paso == 3 && !motor_abierto() && ahora() - t_ayuda > 8))) {
            if (ay_paso == 4) cierre_visto = 1;       /* sin respuesta no se envía nada y el juego sigue */
            en_ayuda = ay_paso = 0; t_estado = ahora();
        }
        double t = en_ajustes || en_perfil || en_partidas || en_ayuda ? 0 : ahora() - t_estado;       /* con los gráficos abiertos no corre la cuenta */
        if ((estado == ALDIA || estado == SINRED) && t > espera()) salir = 1;
        if (estado == LISTO && t > (reparando ? 5 : 2.5)) salir = 1;
        if (estado == NUEVA && primera) { progreso = 0; copiar(texto_progreso, sizeof texto_progreso, "Preparando..."); cambiar(ACTUALIZANDO); motor_lanzar("actualizar"); }
        if (estado == FALLO && t > 15 && !primera) salir = 1;
        /* red lenta: si ya se sabe que hay una versión nueva se ofrece igual, sin esperar las novedades ni el tamaño */
        if (estado == BUSCANDO && t > 18 && v_remoto[0] && strcmp(v_remoto, v_local)) cambiar(NUEVA);
        if (estado == BUSCANDO && t > 18) { copiar(texto_error, sizeof texto_error, "no contestó a tiempo"); cambiar(SINRED); }
        dibujar();
        S.Delay(8);
    }
    /* cerrado con el mando: la ventana espera a que se suelte el botón. Si no, Steam recibe esa apretada en su propio menú (modo juego) */
    for (double t0 = ahora(), suelto = 0; con_mando && ahora() - t0 < 1.5 && !(suelto && ahora() - suelto > 0.25);) {
        Evento e;
        while (S.PollEvent(&e)) if (e.type == EV_CBUTTONUP || e.type == EV_JOYBUTTONUP) suelto = ahora();
        dibujar();
        S.Delay(8);
    }
    if (motor_vivo() && estado == BUSCANDO) motor_cortar();   /* solo se corta la búsqueda, nunca una instalación */
    S.DestroyRenderer(ren);
    S.DestroyWindow(win);
#ifndef _WIN32
    S.Quit();
#endif                        /* en Windows, después de abrir el juego (main) */
    if (motor_abierto()) motor_cerrar();
    char orden[128];
    if (ajustes_orden(orden, sizeof orden)) {
        motor_lanzar(orden);
        if (motor_vivo()) motor_esperar();        /* escribe el ini antes de que abra el juego */
    }
    if (jg.modo != jg_ini.modo || (jg.modo == J_PERSONALIZADO && (jg.vel != jg_ini.vel || jg.inercia != jg_ini.inercia))) {
        if (jg.modo == J_PERSONALIZADO) snprintf(orden, sizeof orden, "jugabilidad:personalizado:%d:%d", jg.vel, jg.inercia);
        else copiar(orden, sizeof orden, jg.modo == J_RECOMENDADO ? "jugabilidad:recomendado" : "jugabilidad:14");
        motor_lanzar(orden);
        if (motor_vivo()) motor_esperar();        /* el juego lee cl.ini al abrir */
    }
    if (cierre_visto) {
        motor_lanzar("cierre:visto");
        if (motor_vivo()) motor_esperar();
    }
    return 0;
}

#ifdef _WIN32
/* primera línea de base\\config\\<nombre> */
static void leer_config(const wchar_t *nombre, wchar_t *dst, int n) {
    wchar_t ruta[1200];
    char u8[2048] = "";
    swprintf(ruta, 1200, L"%ls\\config\\%ls", base, nombre);
    FILE *f = _wfopen(ruta, L"rb");
    if (f) { size_t k = fread(u8, 1, sizeof u8 - 1, f); u8[k] = 0; fclose(f); }
    u8[strcspn(u8, "\r\n")] = 0;
    dst[0] = 0;
    MultiByteToWideChar(CP_UTF8, 0, u8, -1, dst, n);
}

/* el juego salió con una excepción de Windows (0xC0000005 y parecidas): queda en base\\cierre.txt y la próxima vez se pregunta (envio.py).
   Un cierre normal, o desde el Administrador de tareas (1), da otros números; 0xC000013A es cerrar sesión o la consola */
static void anotar_cierre(DWORD c) {
    wchar_t ruta[1200];
    fprintf(stderr, "launcher: el juego salió con %08lx\n", (unsigned long)c);
    if (c == 0xC000013A || ((c >> 30) != 3 && c != 0x80000003 && c != 0x40000015)) return;
    swprintf(ruta, 1200, L"%ls\\cierre.txt", base);
    FILE *f = _wfopen(ruta, L"wb");
    if (f) { fprintf(f, "%08lx\n", (unsigned long)c); fclose(f); }
}

/* 7 mandos y arreglo del público (docs/mandos.md): espera al juego y le cambia la memoria. Va antes de abrirlo. base\\sin-siete-mandos apaga solo los mandos */
static HANDLE poner_mandos(const wchar_t *exe) {
    wchar_t cmd[2600], ruta[1200];
    swprintf(ruta, 1200, L"%ls\\sin-siete-mandos", base);
    BOOL solo_publico = GetFileAttributesW(ruta) != INVALID_FILE_ATTRIBUTES;
    SECURITY_ATTRIBUTES sa = {sizeof sa, NULL, TRUE};
    swprintf(ruta, 1200, L"%ls\\mandos.log", base);
    HANDLE reg = CreateFileW(ruta, GENERIC_WRITE, FILE_SHARE_READ, &sa, CREATE_ALWAYS, 0, NULL);
    STARTUPINFOW si = {.cb = sizeof si, .dwFlags = STARTF_USESTDHANDLES, .hStdOutput = reg, .hStdError = reg};
    PROCESS_INFORMATION pi = {0};
    swprintf(cmd, 2600, L"\"%ls\\bin\\siete-mandos.exe\"%ls \"%ls\"", base, solo_publico ? L" --solo-publico" : L"", exe);
    if (CreateProcessW(NULL, cmd, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, base, &si, &pi)) CloseHandle(pi.hThread);
    else fprintf(stderr, "launcher: no se pudo abrir siete-mandos.exe (%lu)\n", GetLastError());
    if (reg != INVALID_HANDLE_VALUE) CloseHandle(reg);
    return pi.hProcess;
}

static void abrir_juego(void) {
    wchar_t game[1024], exe[1200];
    leer_config(L"juego", game, 1024);
    swprintf(exe, 1200, L"%ls\\fifa14-3dm.exe", game);
    SHELLEXECUTEINFOW e = {.cbSize = sizeof e, .fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_FLAG_NO_UI, .lpFile = exe, .lpDirectory = game, .nShow = SW_SHOWNORMAL};
    HANDLE mandos = game[0] ? poner_mandos(exe) : NULL;
    if (!game[0] || !ShellExecuteExW(&e)) {
        if (mandos) TerminateProcess(mandos, 1);
        fprintf(stderr, "launcher: no se pudo abrir el juego (%lu)\n", GetLastError());
        MessageBoxW(NULL, L"No se pudo abrir FIFA 14. Volvé a correr el instalador para indicar dónde está el juego.", L"FIFA 14 Históricos", MB_ICONERROR);
        return;
    }
    S.Quit();                 /* con el juego ya abierto: SDL2 2.32.10 da de baja dos veces el aviso de mandos y en Wine se cae acá */
    if (e.hProcess) {
        DWORD c = 0;
        WaitForSingleObject(e.hProcess, INFINITE);
        if (GetExitCodeProcess(e.hProcess, &c)) anotar_cierre(c);
        CloseHandle(e.hProcess);
    }
}
#endif

int main(int argc, char **argv) {
#ifdef _WIN32
    HANDLE unico = CreateMutexW(NULL, TRUE, L"fifa14-historicos-launcher");      /* doble clic repetido: uno solo */
    if (unico && GetLastError() == ERROR_ALREADY_EXISTS) return 0;
    GetModuleFileNameW(NULL, base, 1000);                                        /* base/bin/fifa14-launcher.exe -> base */
    for (int k = 0; k < 2; k++) { wchar_t *b = wcsrchr(base, L'\\'); if (b) *b = 0; }
    SetEnvironmentVariableW(L"FIFA14H_BASE", base);
    wchar_t reg[1100];
    swprintf(reg, 1100, L"%ls\\launcher.log", base);
    if (_wfreopen(reg, L"w", stderr)) setvbuf(stderr, NULL, _IONBF, 0);
    launcher(argc, argv);
    if (!primera || estado == LISTO) abrir_juego();
    return 0;
#else
    return launcher(argc, argv);
#endif
}
