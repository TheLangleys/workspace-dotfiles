# Adding shell integration

Add a file to `dot_config/shell/rc.d/`, named `<tool>.sh`. `~/.config/shell/rc.sh` sources every `rc.d/*.sh` into interactive bash and zsh, so the file must work in both: functions, aliases, completions and variables for interactive use. Anything scripts and agents need belongs on `PATH` instead, in `dot_local/bin/`, because non-interactive shells read no rc file.

When testing a snippet, check the arguments the command receives in both Bash and zsh. Pass each value as a separate argument. Brace a variable immediately before a colon, as in `git show "${revision}:path"`, so zsh passes the colon literally. Read line-separated output with `while IFS= read -r line` and pass `"$line"` as one argument.
