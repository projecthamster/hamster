# Hamster - The Gnome Time Tracker

Hamster is time tracking for individuals. It helps you to keep track of how
much time you have spent during the day on activities you choose to track.

This is the main repo. It is standalone (single module).  
All other repositories -`hamster-lib/dbus/cli/gtk`- are part of the separate rewrite effort.  
More context is given in the history section below.

Some additional information is available in the
[wiki](https://github.com/projecthamster/hamster/wiki).

## Installation

Upgrading from an earlier version or switching between install methods? Read
[Upgrading or changing versions](#upgrading-or-changing-versions) first — in
particular, back up your database before changing versions.

### Flatpak (recommended)

[Flatpak](https://flatpak.org/) installs Hamster in a versioned sandbox
independent of your distribution's packages, so all dependencies are handled
for you.

You can install the Hamster Flatpak from [Flathub](https://flathub.org/apps/details/org.gnome.Hamster) via:

```bash
flatpak install flathub org.gnome.Hamster
```

If you would like to install Hamster only for your user, simply pass the
`--user` option to the above command.

To invoke Hamster from the command line, use:

```bash
flatpak run org.gnome.Hamster [args...]
```

Flatpak does not register shell completion on the host. With `bash-completion`
installed, register the bundled completion for Flatpak's exported
`org.gnome.Hamster` command (and `hamster`) with:

```bash
mkdir -p ~/.local/share/bash-completion/completions
flatpak run --command=cat org.gnome.Hamster \
    /app/share/bash-completion/completions/hamster.bash \
    > ~/.local/share/bash-completion/completions/org.gnome.Hamster
```

The Flatpak `exports/bin` directory must be on your `PATH` for the
`org.gnome.Hamster` command to be available.

### Install from packages

#### Debian and Ubuntu

Package status Debian: https://tracker.debian.org/pkg/hamster-time-tracker
Package status Ubuntu: https://launchpad.net/ubuntu/+source/hamster-time-tracker

Installation:
```sudo apt install hamster-time-tracker```
(or graphical package installer).

#### OpenSUSE
https://software.opensuse.org/package/hamster-time-tracker

#### Fedora and EPEL

Package status: https://src.fedoraproject.org/rpms/hamster-time-tracker

As of November 2023, hamster has only been packaged up to fc30 (with hamster version 2.0).

Installation (on releases with existing package):
```sudo dnf install hamster-time-tracker```
(or graphical package installer).

For more recent releases, refer to installation from sources below.

#### Arch Linux

Project status: https://archlinux.org/packages/extra/any/hamster-time-tracker/

Installation:
```sudo pacman -S hamster-time-tracker```

#### Snap

Easy installation on any distribution supporting snap:  
https://snapcraft.io/hamster-snap

The GNOME Shell extension does not work with the snap (upstream extension issue #328).

### macOS (DMG)

Ready-made builds for Apple Silicon (arm64) are attached to
[GitHub Releases](https://github.com/projecthamster/hamster/releases) as
`Hamster-<version>-arm64.dmg`. They are self-contained (no MacPorts, Homebrew
or Xcode needed) and require **macOS 27 or later**; Intel Macs are not
supported. The app follows the system light/dark appearance at launch.
It follows the system language at launch.

1. Download the DMG, double-click it, drag **Hamster.app** to **Applications**,
   then eject the disk image.
2. **First launch (one-time approval):** these builds are ad-hoc signed, not
   notarized, so macOS blocks the first open. Double-click **Hamster.app**,
   click **Done** when macOS blocks it, then open **System Settings → Privacy
   & Security**, scroll to the **Security** section, click **Open Anyway** next
   to Hamster, authenticate, and confirm **Open**. After that, normal
   double-click works. (macOS 15+ removed the old right-click → Open bypass.)

   Terminal alternative:
   ```bash
   xattr -dr com.apple.quarantine /Applications/Hamster.app
   ```

   Locally built DMGs carry no quarantine flag and open directly; the approval
   flow only applies to downloaded copies.

**Command line:** the app bundle doubles as the CLI. To get a `hamster`
command, symlink the launcher into a directory on your `PATH`:

```bash
mkdir -p ~/.local/bin
ln -s ~/Applications/Hamster.app/Contents/MacOS/Hamster ~/.local/bin/hamster
```

No admin rights are required; `/usr/local/bin` with `sudo` works too (adjust
the app path if it is not in `~/Applications`). The GUI and CLI share the same
private bus and data.

Bash completion is bundled inside the app at
`Contents/Resources/share/bash-completion/completions/hamster.bash` but is not
registered automatically. With `bash-completion` installed (the stock macOS
Bash does not load it), link it into the user completion directory:

```bash
mkdir -p ~/.local/share/bash-completion/completions
ln -sf ~/Applications/Hamster.app/Contents/Resources/share/bash-completion/completions/hamster.bash \
    ~/.local/share/bash-completion/completions/hamster
```

Hamster uses the same data locations as a source install:
`~/.local/share/hamster/hamster.db` (database), `~/.config/dconf/user`
(settings), and `~/Library/Caches/org.gnome.Hamster/run` (runtime). To
uninstall, quit Hamster, drag the app to the Trash, and optionally remove
those directories.

*Limitation:* very long `$HOME` paths (more than ~60 characters) can exceed
the 104-byte unix socket limit for the app's private bus; normal
`/Users/<name>` homes are fine.

See [docs/macos.md](docs/macos.md) for building from source with
MacPorts/Homebrew, [docs/macos-dmg-release.md](docs/macos-dmg-release.md) for
the packaging plan, and the
[Releases page](https://github.com/projecthamster/hamster/releases) for
updated release notes.

### Install from sources

#### Dependencies
Hamster needs python 3.10 or newer (not included in below install
commands). Older versions are not supported.

##### Debian-based

###### Ubuntu (tested on 22.04 and newer)

```bash
sudo apt install gettext intltool python3-gi python3-cairo python3-gi-cairo python3-dbus libglib2.0-dev libglib2.0-bin gir1.2-gtk-4.0 gtk-update-icon-cache
# and for documentation
sudo apt install itstool yelp
```

##### openSUSE

Leap-15.0 and Leap-15.1:
```bash
sudo zypper install intltool python3-cairo python3-gobject-Gdk
sudo zypper install itstool yelp
```

##### Fedora

```bash
sudo dnf install gettext intltool python3-pyxdg python3-cairo python3-gobject
sudo dnf install python3-dbus itstool yelp
```

##### Help reader
If the hamster help pages are not accessible ("unable to open `help:hamster-time-tracker`"),
then a [Mallard](https://en.wikipedia.org/wiki/Mallard_(documentation))-capable help reader is required,
such as [yelp](https://wiki.gnome.org/Apps/Yelp/).

#### Download source

##### Git clone

If familiar with github, just clone the repo and `cd` into it.

##### Download

Otherwise, to get the `master` development branch (intended to be quite stable):
```bash
wget https://github.com/projecthamster/hamster/archive/master.zip
unzip master.zip
cd hamster-master
```
or a specific [release](https://github.com/projecthamster/hamster/releases):
```bash
# replace 2.2.2 by the release version
wget https://github.com/projecthamster/hamster/archive/v2.2.2.zip
unzip v2.2.2.zip
cd hamster-2.2.2
```

#### Build and install

```bash
./waf configure build
# thanks to the parentheses the umask of your shell will not be changed
( umask 0022 && sudo ./waf install; )
```
The `umask 0022` is safe for all, but important for users with more restrictive umask,
as discussed [here](https://github.com/projecthamster/hamster/pull/421#issuecomment-520167143).

Hamster installs the `hamster` command along with the `hamster-service` and
`hamster-windows-service` helpers, plus a D-Bus service file and an application
menu entry. Launch Hamster from your application menu or run `hamster` from a
terminal.

##### Flatpak

Alternatively, you can also build a sandboxed
[flatpak](https://www.flatpak.org/) yourself. Add the Flathub remote if needed
and let `flatpak-builder` install the matching GNOME runtime and SDK
automatically:

```bash
flatpak remote-add --user --if-not-exists --from flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak-builder --force-clean --user --install-deps-from=flathub --assumeyes --install \
    build/flatpak/app data/org.gnome.Hamster.flatpak.yml
```

`--install-deps-from=flathub` installs the GNOME runtime and SDK matching the
manifest, so they do not have to be installed or pinned beforehand and unused
dependencies can be removed later.

For a local development build, install `flatpak`, `flatpak-builder`, and
[just](https://just.systems/), then run `just flatpak-build` (or
`just flatpak-rebuild` to rebuild without using the cache). These recipes run
`flatpak-builder` with the Flathub remote and repository setup and dependency
installation enabled, adding the Flathub remote for the current user if needed.
The first build may require a large download. They build the app but do not
install it; use `just flatpak-run` to run it, and `just flatpak-bundle` to
create a standalone bundle. Subsequent
builds reuse dependency caches in `.flatpak-builder`, but Hamster itself is
rebuilt each time: the manifest uses a local directory source so that
uncommitted changes are included.

The app build directory is `build/flatpak/app`; the local repository and bundle
are kept separately in `build/flatpak`. The entire `build/flatpak` directory
can be removed when no longer needed.

#### Uninstall

To undo the last install, just
```bash
sudo ./waf uninstall
```
Afterwards `find /usr -iname hamster` should only list unrelated files (if any).
Otherwise, please see the [wiki section](https://github.com/projecthamster/hamster/wiki/Tips-and-Tricks#uninstall)

##### Flatpak

To remove the installed flatpak, just run:

```bash
flatpak uninstall org.gnome.Hamster
```

#### Troubleshooting

[wiki section](https://github.com/projecthamster/hamster/wiki/Tips-and-Tricks#troubleshooting)

#### Development

During development (back up `hamster.db` first — see
[Upgrading or changing versions](#upgrading-or-changing-versions)),
if only python files are changed 
(*deeper changes such as the migration to gsettings require a new install*)
the changes can be quickly tested by
```
# stop any running Hamster GUI and background services
python3 src/hamster-cli.py --exit-all
python3 src/hamster-service.py &
python3 src/hamster-cli.py
```
Advantage: running uninstalled is detected, and windows are *not* called via
D-Bus, so that all the traces are visible.

Note: the GSettings schema is compiled and located automatically, so no
installed version of hamster is needed.

Shortcut: `just build` runs `./waf configure build` (it does not install).

#### Running tests

Hamster has a limited test suite, that can be run using Python's builtin
unittest module. From the top-level directory, just run:

    python3 -m unittest

This will let unittest automatically find all testcases in all files
called `test_*.py`, and runs them.

To run a subset of tests, specify the import path towards it. For
example, to run just a single test file, class or method respectively
run:

    python3 -m unittest tests.test_stuff
    python3 -m unittest tests.test_stuff.TestFactParsing
    python3 -m unittest tests.test_stuff.TestFactParsing.test_plain_name

Shortcut: `just test` runs the same suite with the test GSettings schema
compiled, and `just lint` runs flake8 on `src` and `tests`.

##### Flatpak

To run the tests inside the flatpak, use:

```bash
flatpak-builder --run build/flatpak/app data/org.gnome.Hamster.flatpak.yml \
    python3 -m unittest
```

Or use `just flatpak-test`, which runs the tests under `xvfb-run` with a
session D-Bus.

### GNOME Shell extension (optional)

The GNOME Shell extension lives in its own repository:
[projecthamster/hamster-shell-extension](https://github.com/projecthamster/hamster-shell-extension).
It is maintained and supports GNOME Shell 46–51.

Install it from the git `develop` branch as described in that repository's
README. The last GitHub release (0.10.0, 2018) and the
[extensions.gnome.org listing](https://extensions.gnome.org/extension/425/)
are severely outdated — do not use them.

The extension is a frontend to Hamster's `org.gnome.Hamster` D-Bus service, so
it needs a Hamster installation that provides that service. It does not work
with the snap. It also works with the Flatpak, which exposes the
`org.gnome.Hamster` D-Bus name.

## Upgrading or changing versions

This section applies when changing versions or switching install methods; it
is not needed for a first install.

### Backup database

This legacy hamster should be stable, and keep database compatibility with previous versions.
It should be possible to try a new version and smoothly roll back to the previous version if preferred.
Nevertheless, things can always go wrong. It is strongly advised to backup the database before any version change !

#### Locate the latest db

```bash
ls --reverse -clt ~/.local/share/hamster*/*.db
```
Backup the last file in the list.


### Stop hamster daemons

When trying a different version, make sure to stop the running Hamster GUI
and background services:

```bash
hamster --exit-all
```

With the Flatpak, use `flatpak run org.gnome.Hamster --exit-all`.

This asks the GUI and services to quit without restarting anything. The next
Hamster command re-activates the services on demand. On macOS the app bundle
also stops its private D-Bus session bus; if nothing is running, `--exit-all`
starts no bus.

### Migrating

#### Migrating data to flatpak

If you would like to retain your data from a non-flatpak installation,
you can do so by running:

```bash
gio copy -b \
    ~/.local/share/hamster/hamster.db \
    ~/.var/app/org.gnome.Hamster/data/hamster/
```

After checking everything works, you can remove the original database.

#### Migrating from hamster-applet

Previously Hamster was installed everywhere under `hamster-applet`. As
the applet is long gone, the paths and file names have changed to
`hamster`. To clean up previous installs follow these steps:

```bash
git checkout d140d45f105d4ca07d4e33bcec1fae30143959fe
./waf configure build --prefix=/usr
sudo ./waf uninstall
```

## Contributing

1. [Fork](https://github.com/projecthamster/hamster/fork) this project
2. Create a topic branch - `git checkout -b my_branch`
3. Push to your branch - `git push origin my_branch`
4. Submit a [Pull Request](https://github.com/projecthamster/hamster/pulls) with your branch
5. That's it!

See [How to contribute](https://github.com/projecthamster/hamster/wiki/How-to-contribute) for more information.


## History

During the period 2015-2017 there was a major effort to
[rewrite hamster](https://github.com/projecthamster/hamster-gtk)
(repositories: `hamster-lib/dbus/cli/gtk`).
Unfortunately, after considerable initial progress the work has remained in alpha state
for some time now. Hopefully the effort will be renewed in the future.

In the meantime, this sub-project aims to pursue development of the "legacy" Hamster
code base, maintaining database compatibility with the widely installed
[v1.04](https://github.com/projecthamster/hamster/releases/tag/hamster-time-tracker-1.04),
but migrating to `Gtk4` and `python3`.  
This will allow package maintainers to provide
new packages for recent releases of mainstream Linux distributions for which the old
1.04-based versions are no longer provided.

With respect to 1.04, some of the GUI ease of use has been lost, especially for handling
tags, and the stats display is minimal now. So if you are happy with your hamster
application and it is still available for your distribution, upgrade is not recommended
yet.

In the meantime recent (v2.2+) releases have good backward data compatibility and are
reasonably usable. The aim is to provide a new stable v3.0 release in the coming
months (i.e. early 2020).
