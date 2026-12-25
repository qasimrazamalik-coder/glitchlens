# Security

## Report a problem

Please use [private vulnerability reporting](https://github.com/qasimrazamalik-coder/glitchlens/security/advisories/new). Do not open a public issue for a security problem. Only the newest release gets fixes.

## What GlitchLens can touch

- It reads the video path it is given, and nothing else. Web addresses and network shares are refused. Playlists (HLS, DASH, concat lists) are refused whatever their file name, because they can point to other files or computers. Only a fixed list of ordinary video and sound containers is opened. A link or mapped drive that you made yourself is followed like any other local path.
- `fix` writes one video. It never writes over the original, and it replaces another existing file only when asked to. While it works, a hidden temporary file (`.glitchlens-...`) lies next to the output; it is removed at the end, also after an error or a cancelled run, but can stay behind if the program is killed.
- On the command line, `look` also saves a picture under a free name such as `look.jpg`, and `look --picture` and `verify --picture` write the picture you name. An existing file is never replaced by a picture. The MCP server writes no pictures to disk.
- It has no telemetry and sends nothing over the network. The MCP server speaks over standard input and output only and opens no port.
- File names, metadata and errors from a video are cleaned before they are shown: control characters are removed and long text is cut. The tool descriptions tell the agent to treat them as data.

## What to keep in mind

- Video files are decoded by FFmpeg inside the PyAV package. FFmpeg is large, and decoders have had security problems. For videos from people you do not trust, keep the package up to date and run GlitchLens in a container.
- The MCP server has the same file access as the user who starts it. An agent that can call it can read any video that user can read, and can write new video files where that user can write.
- Pictures from `look` contain frames of the video. Text inside those frames can try to instruct the agent. GlitchLens cannot remove it.
