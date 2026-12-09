#!/bin/sh
set -eu

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

case "$#:${1:-}" in
    2:--project) placement=$2 ;;
    1:--user) placement=${HOME:?HOME is required for user installation} ;;
    *) fail "Usage: /bin/sh ./install-ace.sh --project /path/to/project | --user" ;;
esac

case "$placement" in
    /*) ;;
    *) placement="./$placement" ;;
esac
root=$(CDPATH= cd -P "$placement" && pwd -P) || fail "Select an existing directory."
pack=$(CDPATH= cd -P "$(dirname "$0")" && pwd -P)
source="$pack/plugins/ace-kit/skills"
manifest="$pack/SKILL-SHA256.txt"

# Reject partial, duplicate or non-Skill inventories before checking files.
LC_ALL=C awk '
    NF != 2 || length($1) != 64 || $1 !~ /^[0-9a-f]+$/ { invalid = 1 }
    $2 !~ /^ace-[a-z-]+\/(SKILL[.]md|agents\/openai[.]yaml|scripts\/select[.]py|references\/experience[.]md)$/ { invalid = 1 }
    seen[$2]++ { invalid = 1 }
    END { exit (invalid || NR != 14) }
' "$manifest" || fail "The package inventory must contain 14 unique Skill files."

# macOS supplies shasum. sha256sum also supports POSIX-shell checks on other hosts.
if command -v shasum >/dev/null 2>&1; then
    (cd "$source" && shasum -a 256 -c "$manifest") >/dev/null || fail "Skill checksum verification failed."
elif command -v sha256sum >/dev/null 2>&1; then
    (cd "$source" && sha256sum -c "$manifest") >/dev/null || fail "Skill checksum verification failed."
else
    fail "shasum or sha256sum is required to verify the package."
fi

agents="$root/.agents"
skills="$agents/skills"
target="$skills/ace-kit"
for directory in "$agents" "$skills"; do
    if [ -L "$directory" ] || { [ -e "$directory" ] && [ ! -d "$directory" ]; }; then
        fail "Expected a regular directory: $directory"
    fi
done
mkdir -p "$skills"
lock="$agents/.ace-kit.lock"
mkdir "$lock" || fail "An ACE install is in progress or left a lock in $agents."
stage=
cleanup() {
    case "$stage" in
        "$agents"/.ace-kit-stage.*) [ ! -d "$stage" ] || [ -L "$stage" ] || rm -rf "$stage" ;;
    esac
    rmdir "$lock"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

for name in ace-kit ace-strategy ace-phase-gate ace-evidence ace-review ace-failure ace-distill; do
    if [ -e "$skills/$name" ] || [ -L "$skills/$name" ]; then
        fail "An ACE directory already exists: $skills/$name"
    fi
done

stage=$(mktemp -d "$agents/.ace-kit-stage.XXXXXXXX")
while IFS=' ' read -r checksum relative; do
    case "$relative" in
        ace-*/SKILL.md|ace-*/agents/openai.yaml|ace-*/scripts/select.py|ace-*/references/experience.md) ;;
        *) fail "The package inventory includes an invalid entry." ;;
    esac
    case "/$relative/" in
        */../*|*/./*|*'\'*|*'//'* ) fail "The package inventory includes an invalid path." ;;
    esac
    mkdir -p "$stage/$(dirname "$relative")"
    cp -p "$source/$relative" "$stage/$relative"
done < "$manifest"
chmod 755 "$stage"
if [ -e "$target" ] || [ -L "$target" ]; then
    fail "An ACE directory already exists: $target"
fi
mv "$stage" "$target"
stage=
printf 'Installed ACE Kit 0.1.0-alpha.1 (Lite) to %s\n' "$target"
