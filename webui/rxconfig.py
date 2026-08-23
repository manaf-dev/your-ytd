import reflex as rx

config = rx.Config(
    app_name="webui",
    backend_port=8080,
    plugins=[
        rx.plugins.SitemapPlugin(),
        rx.plugins.TailwindV4Plugin(),
        rx.plugins.RadixThemesPlugin(
            theme=rx.theme(appearance="dark", accent_color="violet", gray_color="slate")
        ),
    ],
)
