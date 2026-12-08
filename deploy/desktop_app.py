import webview

if __name__ == "__main__":
    webview.create_window(
        title="NMTG Production",
        url="http://127.0.0.1:5000/",
        width=1400,
        height=850,
        resizable=True,
        maximized=True
    )

    webview.start()
