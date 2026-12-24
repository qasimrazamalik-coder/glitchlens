# Security

## Report a problem

Please use [private vulnerability reporting](https://github.com/qasimrazamalik-coder/glitchlens/security/advisories/new). Do not open a public issue for a security problem. Only the newest release gets fixes.

## What GlitchLens can touch

- It reads the video path it is given, and nothing else. Web addresses, network streams, and playlists that point to other files are refused.
- It writes one file, the output of `fix`. It never writes over the original, and it replaces another existing file only when asked to.
- It has no telemetry and sends nothing over the network. The MCP server speaks over standard input and output only and opens no port.
- File names, metadata and errors from a video are cleaned before they are shown: control characters are removed and long text is cut. The tool descriptions tell the agent to treat them as data.

## What to keep in mind

- Video files are decoded by FFmpeg inside the PyAV package. FFmpeg is large, and decoders have had security problems. For videos from people you do not trust, keep the package up to date and run GlitchLens in a container.
- The MCP server has the same file access as the user who starts it. An agent that can call it can read any video that user can read, and can write new video files where that user can write.
- Pictures from `look` contain frames of the video. Text inside those frames can try to instruct the agent. GlitchLens cannot remove it.
