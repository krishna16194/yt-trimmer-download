// Where the front-end sends API requests (/info, /start, /progress, /file).
//
// Local dev:  leave this empty ("") so the page talks to the Flask server
//             that served it.
// Cloudflare: set this to your deployed backend's URL, e.g.
//             window.API_BASE = "https://yt-trimmer.onrender.com";
//             (no trailing slash)
window.API_BASE = "";
