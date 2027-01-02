# Sourced by backup.sh and restore.sh: read settings from .env the way Docker
# Compose does. Running .env as shell breaks on values Compose accepts, such as
# DEFAULT_FROM_EMAIL=Vagemo <notifications@vagemo.com>.
#
#   load_env NAME...   set each variable that .env defines; leave the rest alone
load_env() {
  [ -r .env ] || { echo "Can't read .env in $(pwd)" >&2; return 1; }
  for _name in "$@"; do
    _line="$(grep -E "^[[:space:]]*(export[[:space:]]+)?${_name}[[:space:]]*=" .env | tail -n 1 | tr -d '\r')"
    [ -n "$_line" ] || continue
    # Take the text inside quotes, or else drop a trailing " # comment" and spaces.
    _value="$(printf '%s\n' "$_line" | sed -E \
      -e 's/^[^=]*=[[:space:]]*//' \
      -e "/^'/{s/^'([^']*)'.*/\1/;b" -e '}' \
      -e '/^"/{s/^"([^"]*)".*/\1/;b' -e '}' \
      -e 's/(^|[[:space:]]+)#.*$//' -e 's/[[:space:]]+$//')"
    # Only the name is expanded here; the value is never run.
    eval "export $_name=\"\$_value\""
  done
}
