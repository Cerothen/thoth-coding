# Services

The programs that Thoth installed on this machine. Their state is also on the [Overview](overview.md#service-cards).

## The list

Click a service for its details. **Restart**, **Start** and **Stop** are in the menu of each row, and tick boxes do it for several at once. Services without these commands are not run by Thoth itself.

> **Warning:** Stopping the router stops the Hub too. You can then only start it on the machine.

## Details

| Tab | What is there |
| --- | --- |
| **General** | State, version, memory and all addresses |
| **Log** | The latest lines. New ones appear by themselves |
| **Reachable from** | Whether only this machine or the whole network can reach its port |
| **Secrets** | Passwords and keys. They stay hidden until you show them |
| **Files** | Its settings, to read |
| **Commands** | The same from the command line |

## Root terminal

A shell as root in the browser. It is off until you turn it on with `thoth hub terminal on`. It ends when you close the window.
