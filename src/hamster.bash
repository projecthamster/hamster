# bash completion for hamster

_hamster_helper()
{
    local line
    while IFS= read -r line; do
        [ -n "$line" ] && COMPREPLY+=("$line")
    done < <("$_hamster_cmd" "$@" 2>/dev/null)
}

_hamster()
{
    local cur prev opts action word i skip_next arg_count
    COMPREPLY=()
    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"
    _hamster_cmd="${COMP_WORDS[0]}"

    opts="activities add about categories continue current edit export list overview preferences prefs resume search start stop track toggle version --exit-all --log --help -h"

    case "${prev}" in
        --log)
            COMPREPLY=( $(compgen -W "DEBUG INFO WARNING ERROR CRITICAL" -- "${cur}") )
            return 0
            ;;
        --exit-all|--help|-h)
            return 0
            ;;
    esac

    case "${cur}" in
        --log=*)
            COMPREPLY=( $(compgen -W "DEBUG INFO WARNING ERROR CRITICAL" \
                -P "--log=" -- "${cur#--log=}") )
            return 0
            ;;
    esac

    # Find the action token, skipping global options and their values.
    action=""
    arg_count=0
    skip_next=0
    i=1
    while [ "$i" -lt "$COMP_CWORD" ]; do
        word="${COMP_WORDS[$i]}"
        if [ "$skip_next" = 1 ]; then
            skip_next=0
        elif [ "$word" = "--log" ]; then
            skip_next=1
        elif [ "${word#-}" != "$word" ]; then
            :
        elif [ -z "$action" ]; then
            action="$word"
        else
            arg_count=$((arg_count + 1))
        fi
        i=$((i + 1))
    done

    if [ -n "$action" ]; then
        case "${action}" in
            start|add|track)
                if [ "$arg_count" -eq 0 ]; then
                    _hamster_helper "assist" "start" "${cur}"
                fi
                ;;
            export)
                if [ "$arg_count" -eq 0 ]; then
                    _hamster_helper "assist" "export" "${cur}"
                fi
                ;;
            resume)
                if [ "$arg_count" -eq 0 ] && [ "$prev" != "--no-gap" ]; then
                    COMPREPLY=( $(compgen -W "--no-gap" -- "${cur}") )
                fi
                ;;
        esac
        return 0
    fi

    COMPREPLY=( $(compgen -W "${opts}" -- "${cur}") )
    return 0
}
complete -F _hamster hamster org.gnome.Hamster
