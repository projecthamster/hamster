# - coding: utf-8 -
"""macOS-specific runtime helpers."""

import sys


def setup_app_name(name="Hamster"):
    """Name the macOS application menu after the app, not the interpreter.

    The bundle runs the GUI with the bundled CPython, so AppKit titles the
    application menu after NSProcessInfo's process name ("python3.x").  Set
    the process name to the app name instead.  Call this before gtk_init:
    AppKit picks up the process name while initializing NSApplication, so
    setting it in GtkApplication::startup would be too late.  No-op on other
    platforms; failures are swallowed so startup can never be broken by it.
    """
    if sys.platform != "darwin":
        return
    try:
        import ctypes

        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = objc.objc_msgSend
        send.restype = ctypes.c_void_p
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        def sel(selector):
            return objc.sel_registerName(selector.encode())

        process_info = send(objc.objc_getClass(b"NSProcessInfo"),
                            sel("processInfo"))
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p]
        ns_name = send(objc.objc_getClass(b"NSString"),
                       sel("stringWithUTF8String:"), name.encode())
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        send(process_info, sel("setProcessName:"), ns_name)
    except Exception:
        pass
