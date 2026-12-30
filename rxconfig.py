import os

import reflex as rx

config = rx.Config(
    app_name="agui_client",
    frontend_port=int(os.environ.get("AGUI_FRONTEND_PORT", "3000")),
    backend_port=int(os.environ.get("AGUI_BACKEND_PORT", "8001")),
    telemetry_enabled=False,
    plugins=[rx.plugins.RadixThemesPlugin()],
    disable_plugins=[rx.plugins.SitemapPlugin],
)
