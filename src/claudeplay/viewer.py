'''a read-only text window, run in its own process so tk never shares a thread with the tray's icon loop'''

import subprocess
import sys
import threading

from . import winutil

EMPTY = '(no instructions)'


def show(text: str, title: str) -> None:
    ''' open a window showing text; the text goes over stdin, so it is never written to disk '''
    proc = subprocess.Popen(
        [sys.executable, '-m', 'claudeplay.viewer', title],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=winutil.CREATE_NO_WINDOW,
    )

    def feed() -> None:
        # off the menu's thread: a long text fills the pipe until the window has started and read it
        try:
            proc.stdin.write(text.encode('utf-8'))
            proc.stdin.close()
        except OSError:
            pass

    threading.Thread(target=feed, daemon=True).start()


def main() -> None:
    import tkinter as tk
    from tkinter.scrolledtext import ScrolledText

    title = sys.argv[1] if len(sys.argv) > 1 else 'claudeplay'
    text = sys.stdin.buffer.read().decode('utf-8')
    root = tk.Tk()
    root.title(title)
    view = ScrolledText(root, wrap='word', width=100, height=40, font=('Consolas', 10), padx=8, pady=8)
    view.insert('1.0', text or EMPTY)
    # disabled still lets the text be selected and copied, but not changed
    view.configure(state='disabled')
    view.pack(fill='both', expand=True)

    def select_all(_event) -> str:
        view.tag_add('sel', '1.0', 'end')
        return 'break'

    view.bind('<Control-a>', select_all)
    view.focus_set()
    root.bind('<Escape>', lambda _event: root.destroy())
    root.lift()
    root.focus_force()
    root.mainloop()


if __name__ == '__main__':
    main()
