#!/bin/bash
set -euo pipefail

die() {
    printf 'OpenRCT2 startup: %s\n' "$*" >&2
    exit 1
}

# The mounted serverfiles tree owns the config and saves for every launch.
default_files=/home/container/serverdata/serverfiles
server_files=${SERVER_FILES_DIR:-$default_files}
[[ "$server_files" = /* ]] || die "SERVER_FILES_DIR must be absolute"
server_files=${server_files%/}
save_dir="$server_files/saves"
data_dir="$server_files/user-data"
save_name=${GAME_SAVE_NAME:-docker.park}
case "$save_name" in
    /*|..|../*|*/../*|*/..) die "GAME_SAVE_NAME must be relative to the saves directory" ;;
esac
save_path="$save_dir/$save_name"

# Older imported eggs still provide --config-path and --save-path. OpenRCT2
# has no such options. Accept the shipped directory values only, and always
# pass the same real user-data directory and positional park used below.
# Preserve extra native options without eval or pathname expansion.
extra_args=()
old_args=()
[[ "${GAME_CONFIG:-}" != *$'\n'* && "${GAME_CONFIG:-}" != *$'\r'* ]] || die "GAME_CONFIG must be a single line"
read -r -a old_args <<< "${GAME_CONFIG:-}"
while (( ${#old_args[@]} )); do
    arg=${old_args[0]}
    old_args=("${old_args[@]:1}")
    case "$arg" in
        --config-path|--save-path|--user-data-path)
            (( ${#old_args[@]} )) || die "$arg requires a directory"
            value=${old_args[0]}
            old_args=("${old_args[@]:1}")
            ;;
        --config-path=*|--save-path=*|--user-data-path=*)
            value=${arg#*=}
            arg=${arg%%=*}
            ;;
        *) extra_args+=("$arg"); continue ;;
    esac
    case "$arg" in
        --save-path) expected=$save_dir; legacy="$default_files/saves" ;;
        *) expected=$data_dir; legacy="$default_files/user-data" ;;
    esac
    if [[ "${value%/}" != "$expected" && "${value%/}" != "$legacy" ]]; then
        die "$arg conflicts with the serverfiles tree; use SERVER_FILES_DIR for a different tree"
    fi
done

# Never create an empty file and pretend it is a valid saved park.
mkdir -p "$save_dir" "$data_dir/logs"
[[ -f "$save_path" && -s "$save_path" ]] || die "Provide a non-empty saved park at $save_path"

# Validate values before modifying the existing INI. OpenRCT2 booleans
# read true/false (not 1/0); strings follow its quoted/escaped INI syntax.
ini_bool() {
    case "${2,,}" in
        1|true) printf true ;;
        0|false) printf false ;;
        *) die "$1 must be 0/1 or true/false" ;;
    esac
}
ini_integer() {
    local key=$1 value=$2 minimum=$3 maximum=$4
    [[ "$value" =~ ^[0-9]+$ && "${#value}" -le 5 ]] || die "$key must be an integer"
    local number=$((10#$value))
    (( number >= minimum && number <= maximum )) || die "$key is outside $minimum..$maximum"
    printf '%s' "$number"
}
ini_string() {
    local key=$1 value=$2
    [[ "$value" != *$'\n'* && "$value" != *$'\r'* ]] || die "$key cannot contain a newline"
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//\'/\\\'}
    printf '"%s"' "$value"
}

# Use process environment instead of awk -v so backslashes and special
# characters are not reinterpreted by awk. Only these managed keys change.
unset ORCT_PORT ORCT_PASSWORD ORCT_NAME ORCT_MAX ORCT_PUBLIC ORCT_PAUSE ORCT_LOG ORCT_AUTOSAVE
# The Wings primary allocation is the default; a separately selected game
# port remains an explicit override for servers with additional allocations.
if [[ -n "${GAME_PORT:-}" ]]; then
    ORCT_PORT=$(ini_integer GAME_PORT "$GAME_PORT" 1 65535)
    if [[ -n "${SERVER_PORT:-}" ]]; then
        allocated_port=$(ini_integer SERVER_PORT "$SERVER_PORT" 1 65535)
        if [[ "$ORCT_PORT" != "$allocated_port" ]]; then
            printf 'GAME_PORT differs from SERVER_PORT; ensure port %s is allocated to this server.\n' "$ORCT_PORT" >&2
        fi
    fi
    export ORCT_PORT
elif [[ -n "${SERVER_PORT:-}" ]]; then
    ORCT_PORT=$(ini_integer SERVER_PORT "$SERVER_PORT" 1 65535)
    export ORCT_PORT
fi
# The previously shipped egg value is a public placeholder, not a selected
# secret. Do not overwrite a mounted password or create a shared credential.
if [[ "${GAME_PASSWORD:-}" == Docker ]]; then
    echo "Ignoring legacy GAME_PASSWORD placeholder; set a unique password for access control." >&2
elif [[ -n "${GAME_PASSWORD:-}" ]]; then
    ORCT_PASSWORD=$(ini_string GAME_PASSWORD "$GAME_PASSWORD"); export ORCT_PASSWORD
fi
if [[ -n "${SERVER_NAME:-}" ]]; then ORCT_NAME=$(ini_string SERVER_NAME "$SERVER_NAME"); export ORCT_NAME; fi
if [[ -n "${MAX_PLAYERS:-}" ]]; then ORCT_MAX=$(ini_integer MAX_PLAYERS "$MAX_PLAYERS" 0 255); export ORCT_MAX; fi
if [[ -n "${PUBLIC:-}" ]]; then ORCT_PUBLIC=$(ini_bool PUBLIC "$PUBLIC"); export ORCT_PUBLIC; fi
if [[ -n "${PAUSE_NO_CLIENTS:-}" ]]; then ORCT_PAUSE=$(ini_bool PAUSE_NO_CLIENTS "$PAUSE_NO_CLIENTS"); export ORCT_PAUSE; fi
if [[ -n "${LOG_ACTIONS:-}" ]]; then ORCT_LOG=$(ini_bool LOG_ACTIONS "$LOG_ACTIONS"); export ORCT_LOG; fi

# Config::general.autosave is an enum, not an arbitrary minute count.
# Older eggs shipped 10 minutes; use the closest more frequent native
# interval (5 minutes) and warn instead of silently treating 10 as an enum.
if [[ -n "${AUTOSAVE_ENABLED:-}" || -n "${AUTOSAVE_INTERVAL:-}" ]]; then
    enabled=$(ini_bool AUTOSAVE_ENABLED "${AUTOSAVE_ENABLED:-1}")
    if [[ "$enabled" = false ]]; then
        ORCT_AUTOSAVE=5
    else
        case "${AUTOSAVE_INTERVAL:-5}" in
            1) ORCT_AUTOSAVE=0 ;;
            5) ORCT_AUTOSAVE=1 ;;
            10) ORCT_AUTOSAVE=1; echo "Legacy 10-minute autosave is unsupported; using 5 minutes." >&2 ;;
            15) ORCT_AUTOSAVE=2 ;;
            30) ORCT_AUTOSAVE=3 ;;
            60) ORCT_AUTOSAVE=4 ;;
            *) die "AUTOSAVE_INTERVAL must be 1, 5, 15, 30 or 60 minutes" ;;
        esac
    fi
    export ORCT_AUTOSAVE
fi

config_file="$data_dir/config.ini"
if [[ -L "$config_file" || ( -e "$config_file" && ! -f "$config_file" ) ]]; then
    die "config.ini must be a regular file, not a symlink or directory"
fi

if [[ -v ORCT_PORT || -v ORCT_PASSWORD || -v ORCT_NAME || -v ORCT_MAX || -v ORCT_PUBLIC || -v ORCT_PAUSE || -v ORCT_LOG || -v ORCT_AUTOSAVE ]]; then
    echo "Checking config.ini configuration..."
    config_input=$config_file
    [[ -f "$config_input" ]] || config_input=/dev/null
    config_tmp=$(mktemp "$data_dir/.config.ini.XXXXXX")
    trap 'rm -f -- "$config_tmp"' EXIT
    # OpenRCT2 matches sections/keys case-insensitively and reads the last
    # repeated section and key. Replace only requested keys in the final
    # matching section; retain all unrelated settings, comments and sections.
    awk '
        function add(s, k, e) {
            if (e in ENVIRON) {
                val[s,k] = ENVIRON[e]
                order[++count] = s SUBSEP k
                needed[s] = 1
            }
        }
        function flush(s, i, a, key) {
            for (i=1; i<=count; i++) {
                key=order[i]; split(key, a, SUBSEP)
                if (a[1]==s && !written[key]) {
                    print a[2] " = " val[key]
                    written[key]=1
                }
            }
        }
        BEGIN {
            add("network","default_port","ORCT_PORT")
            add("network","default_password","ORCT_PASSWORD")
            add("network","server_name","ORCT_NAME")
            add("network","maxplayers","ORCT_MAX")
            add("network","advertise","ORCT_PUBLIC")
            add("network","pause_server_if_no_clients","ORCT_PAUSE")
            add("network","log_server_actions","ORCT_LOG")
            add("general","autosave","ORCT_AUTOSAVE")
        }
        # The native reader accepts CR, LF and CRLF. Split bare CR boundaries
        # inside LF records, retaining terminal CR on unchanged CRLF lines.
        function collect(raw, line) {
            n++
            lines[n]=raw
            line=raw
            if (n==1) sub(/^\357\273\277/, "", line)
            sub(/^[[:space:]]+/, "", line)
            if (line ~ /^\[[^]]+\]/) {
                section=tolower(substr(line,2,index(line,"]")-2))
                header[n]=section
                last_section[section]=n
                current=n
            }
            owner[n]=current
            if (line ~ /^[^#=]+=/) {
                key=substr(line,1,index(line,"=")-1)
                sub(/[[:space:]]+$/, "", key)
                key=tolower(key)
                if ((section,key) in val) {
                    property[n]=key
                    last_property[current,key]=n
                }
            }
        }
        {
            record=$0
            while ((cr=index(record,"\r")) && cr < length(record)) {
                collect(substr(record,1,cr-1))
                record=substr(record,cr+1)
            }
            collect(record)
        }
        END {
            current=0
            for (i=1; i<=n; i++) {
                if (i in header) {
                    if (current && last_section[header[current]]==current) flush(header[current])
                    current=i
                }
                s=header[current]
                if (i in property && last_section[s]==owner[i]) {
                    k=property[i]
                    if (last_property[current,k]==i) {
                        print k " = " val[s,k]
                        written[s,k]=1
                    }
                } else print lines[i]
            }
            if (current && last_section[header[current]]==current) flush(header[current])
            for (j=1; j<=2; j++) {
                s=(j==1 ? "network" : "general")
                if (needed[s] && !(s in last_section)) {
                    if (n || j==2 && needed["network"]) print ""
                    print "[" s "]"
                    flush(s)
                }
            }
        }
    ' "$config_input" > "$config_tmp"
    if [[ -f "$config_file" ]]; then chmod --reference="$config_file" "$config_tmp"; fi
    if ! cmp -s "$config_tmp" "$config_file"; then mv -f -- "$config_tmp" "$config_file"; fi
    rm -f -- "$config_tmp"
    trap - EXIT
fi

# Preserve existing admin/user schema; stop if an explicitly requested update fails.
users_file="$data_dir/users.json"
echo "Ensuring users.json exists and matches schema..."
if [[ ! -f "$users_file" ]]; then
    printf '[]\n' > "$users_file"
fi
if [[ -n "${ADMIN_NAME:-}" && -n "${ADMIN_HASH:-}" ]]; then
    echo "Updating admin user..."
    users_tmp=$(mktemp "$data_dir/.users.json.XXXXXX")
    trap 'rm -f -- "$users_tmp"' EXIT
    if ! jq -e -s --arg name "$ADMIN_NAME" --arg hash "$ADMIN_HASH" '
        # Slurp and require exactly one JSON document. Otherwise jq can
        # emit several arrays, which would replace the file with invalid JSON.
        if length == 1 then .[0] else error("expected one users.json document") end
        | if type == "array" then .
          elif type == "object" and keys == ["admin"]
               and (.admin | type == "object")
               and (.admin.name | type == "string")
               and (.admin.hash | type == "string") then [.admin]
          else error("expected user array or generated admin object")
          end
        | map(if .name == $name then .hash = $hash else . end)
        + (if any(.name == $name) | not then [{"name": $name, "hash": $hash}] else [] end)
    ' "$users_file" > "$users_tmp" || [[ ! -s "$users_tmp" ]]; then
        die "Cannot update admin user in users.json; original file preserved"
    fi
    chmod --reference="$users_file" "$users_tmp"
    mv -f -- "$users_tmp" "$users_file"
    trap - EXIT
fi

echo "Configuration complete, starting OpenRCT2 server..."
cd "$save_dir"
exec openrct2-cli host "$save_path" --headless --user-data-path "$data_dir" "${extra_args[@]}"
