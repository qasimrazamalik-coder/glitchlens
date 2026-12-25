# Security

## Report a problem

Please use [private vulnerability reporting](https://github.com/qasimrazamalik-coder/glitchlens/security/advisories/new). Do not open a public issue for a security problem. Only the newest release gets fixes.

## What GlitchLens can touch

- The video tools read the path they are given, and nothing else. Web addresses and network shares are refused. Playlists (HLS, DASH, concat lists) are refused whatever their file name, because they can point to other files or computers. Only a fixed list of ordinary video and sound containers is opened. A link or mapped drive that you made yourself is followed like any other local path.
- `fix` writes one video. It never writes over the original, and it replaces another existing file only when asked to. While it works, a hidden temporary file (`.glitchlens-...`) lies next to the output; it is removed at the end, also after an error or a cancelled run, but can stay behind if the program is killed.
- On the command line, `look` also saves a picture under a free name such as `look.jpg`, and `look --picture` and `verify --picture` write the picture you name. An existing file is never replaced by a picture. The MCP server writes pictures to disk only when `keep` is given to `check_site` or `check_app`.
- `site` opens the web address it is given in a fresh browser without your cookies. It opens pages of that host only, also after redirects, stops every request other than GET, HEAD and OPTIONS, sends nothing over WebSockets, starts no shared or service workers, takes no downloads and never signs in. It presses buttons only when asked, and only on a site of this computer; buttons that can send a form or whose name or code sounds like a change are left out. A page itself can load files and frames from other hosts, and its own scripts can make GET requests, as in any browser. A server that changes data on GET is not protected.
- `app` reads the controls and the picture of one window, and records the sound of the whole computer for up to 60 seconds, longer if steps take longer. If the window name does not match, it lists the titles of up to 8 open windows. Steps go to SeaDive, a separate program, one at a time. They cannot type, and many English names that send, start, delete or confirm something are refused. That list cannot be complete: a program can give any button any name. Nothing is pressed without `drive`, and nothing after the check has ended or was cancelled.
- Recordings are deleted after the check unless `keep` is given; they can stay behind in the temporary folder if the program is killed. `keep` writes into a folder on this computer and never replaces a file.
- What a page reports about itself can be falsified by the page. A hostile page can hide its faults or invent some; it cannot add lines to the answer.
- An agent that can call `site` can open any address that this computer can reach, including your own network. Link-local and known cloud metadata addresses are refused.
- It has no telemetry. Apart from `site`, it sends nothing over the network. The MCP server speaks over standard input and output only and opens no port.
- File names, metadata and errors from a video are cleaned before they are shown: control characters are removed and long text is cut. The tool descriptions tell the agent to treat them as data.

## What to keep in mind

- Video files are decoded by FFmpeg inside the PyAV package. FFmpeg is large, and decoders have had security problems. For videos from people you do not trust, keep the package up to date and run GlitchLens in a container.
- The MCP server has the same file access as the user who starts it. An agent that can call it can read any video that user can read, and can write new video files where that user can write.
- Pictures from `look` contain frames of the video. Text inside those frames can try to instruct the agent. GlitchLens cannot remove it.
