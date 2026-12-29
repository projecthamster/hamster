# bash completion for hamster

_hamster_helper()
{
    local IFS=$'\n'
    COMPREPLY+=( $(
        "$_hamster_cmd" "$@" 2>/dev/null ) )
}

_hamster()
{
    local cur prev opts base
    COMPREPLY=()
    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"
    _hamster_cmd="${COMP_WORDS[0]}"

    #
    #  The basic options we'll complete.
    #
    opts="activities categories current export list search start stop --exit-all "


    #
    #  Complete the arguments to some of the basic commands.
    #
    case "${prev}" in

    start|export)
        _hamster_helper "assist" "$prev" "$cur"
        return 0
        ;;

    esac

   COMPREPLY=($(compgen -W "${opts}" -- ${cur}))
   return 0
}
complete -F _hamster hamster org.gnome.Hamster
