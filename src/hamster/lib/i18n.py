# - coding: utf-8 -
import glob
import os
import locale, gettext

import hamster


def setup_i18n():
    #determine location of po files

    # to avoid confusion, we won't translate unless running installed
    # reason for that is that bindtextdomain is expecting
    # localedir/language/LC_MESSAGES/domain.mo format, but we have
    # localedir/language.mo at it's best (after build)
    # and there does not seem to be any way to run straight from sources
    if hamster.installed:
        from hamster import defs  # only available when running installed
        # HAMSTER_DATA_DIR lets a relocatable bundle override the
        # install-time path baked into defs.DATA_DIR.
        data_dir = os.environ.get("HAMSTER_DATA_DIR") or defs.DATA_DIR
        locale_dir = os.path.realpath(os.path.join(data_dir, "locale"))

        for module in (locale,gettext):
            # python-build-standalone CPython is built without gettext in
            # _locale, so locale has no bindtextdomain/textdomain there.
            if hasattr(module, 'bindtextdomain'):
                module.bindtextdomain('hamster', locale_dir)
            if hasattr(module, 'textdomain'):
                module.textdomain('hamster')

        gettext.install("hamster", locale_dir)

    else:
        gettext.install("hamster-uninstalled")


def setup_gtk_locale():
    """Rebind GTK's own stock strings (gtk40 domain) to the bundle locale.

    GTK binds its 'gtk40' translations to its compile-time locale directory
    (e.g. /opt/local/share/locale) during Gtk.init(), so a relocatable bundle
    would show English file chooser buttons even when gtk40.mo catalogs are
    bundled.  Call this after Gtk.init() (e.g. in GtkApplication::startup) to
    rebind the domain to the bundle's locale directory.

    Only bindtextdomain is called: the default text domain must stay
    'hamster'.  Only Python exceptions are swallowed; a C-level crash (e.g.
    a bad pointer dereference in ctypes) would not be caught here.
    """
    data_dir = os.environ.get("HAMSTER_DATA_DIR")
    if not data_dir:
        return
    try:
        locale_dir = os.path.realpath(os.path.join(data_dir, "locale"))
        if not glob.glob(os.path.join(locale_dir, "*", "LC_MESSAGES",
                                      "gtk40.mo")):
            return
        if hasattr(locale, "bindtextdomain"):
            locale.bindtextdomain("gtk40", locale_dir)
            if hasattr(locale, "bind_textdomain_codeset"):
                locale.bind_textdomain_codeset("gtk40", "UTF-8")
            return
        # python-build-standalone CPython is built without gettext in
        # _locale, so locale.bindtextdomain is absent there.  Call the
        # bundled libintl via ctypes (same approach as the bundle's
        # sitecustomize shim).  HAMSTER_DATA_DIR is <Resources>/share.
        import ctypes
        resources = os.path.dirname(os.path.abspath(data_dir))
        libs = sorted(glob.glob(
            os.path.join(resources, "lib", "libintl*.dylib")))
        if not libs:
            return
        intl = ctypes.CDLL(libs[0])
        # Return values are intentionally ignored: set restype to None (void)
        # so ctypes does not convert the returned char* to a Python string.
        # A c_char_p restype would strlen() the pointer, and if libintl ever
        # returns a garbage pointer that segfaults (uncatchable from Python).
        intl.bindtextdomain.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        intl.bindtextdomain.restype = None
        intl.bindtextdomain(b"gtk40", os.fsencode(locale_dir))
        if hasattr(intl, "bind_textdomain_codeset"):
            intl.bind_textdomain_codeset.argtypes = [
                ctypes.c_char_p, ctypes.c_char_p]
            intl.bind_textdomain_codeset.restype = None
            intl.bind_textdomain_codeset(b"gtk40", b"UTF-8")
    except Exception:
        pass


def C_(ctx, s):
    """Provide qualified translatable strings via context.
        Taken from gnome-games.
    """
    translated = gettext.gettext('%s\x04%s' % (ctx, s))
    if '\x04' in translated:
        # no translation found, return input string
        return s
    return translated
