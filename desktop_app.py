import webview

if __name__ == "__main__":
    webview.create_window(
        title="NMTG Production",
        url="http://192.168.1.29:5000/",
        width=1400,
        height=850,
        resizable=True,
        maximized=True
    )

    webview.start()
