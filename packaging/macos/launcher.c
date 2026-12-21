/* KiTherm.app/Contents/MacOS/KiTherm: starts the app's own Python on boot.py.
 *
 *   Contents/Resources/python/bin/python3 -I -X pycache_prefix=~/Library/Caches/KiTherm/pycache \
 *       Contents/Resources/boot.py [args]
 *
 * pycache_prefix from the very start, so Python never writes .pyc files
 * inside the app (that would break its signature seal).
 * A compiled launcher (not a shell script) so the bundle's main executable is
 * a real, signed binary. KiTherm's output goes to ~/Library/Logs/KiTherm
 * (KITHERM_APP_LOG=1) unless the caller set KITHERM_APP_LOG itself.
 * Built by packaging/build.py with clang. */
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char *argv[]) {
    char exe[PATH_MAX], real[PATH_MAX], py[PATH_MAX], boot[PATH_MAX], pyc[PATH_MAX + 32];
    uint32_t size = sizeof exe;
    if (_NSGetExecutablePath(exe, &size) != 0 || !realpath(exe, real)) {
        fprintf(stderr, "KiTherm: cannot find its own path\n");
        return 1;
    }
    char *slash = strrchr(real, '/');          /* .../Contents/MacOS/KiTherm */
    if (!slash) return 1;
    *slash = 0;                                /* .../Contents/MacOS */
    snprintf(py, sizeof py, "%s/../Resources/python/bin/python3", real);
    snprintf(boot, sizeof boot, "%s/../Resources/boot.py", real);
    const char *home = getenv("HOME");
    snprintf(pyc, sizeof pyc, "pycache_prefix=%s/Library/Caches/KiTherm/pycache", home ? home : "/tmp");
    setenv("KITHERM_APP_LOG", "1", 0);
    char **args = calloc((size_t)argc + 6, sizeof(char *));
    if (!args) return 1;
    int n = 0;
    args[n++] = py;
    args[n++] = "-I";
    args[n++] = "-X";
    args[n++] = pyc;
    args[n++] = boot;
    for (int i = 1; i < argc; i++) args[n++] = argv[i];
    args[n] = NULL;
    execv(py, args);
    perror("KiTherm: could not start its Python");
    return 1;
}
