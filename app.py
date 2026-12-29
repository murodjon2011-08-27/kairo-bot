import sys
import html

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QFrame,
    QStackedWidget, QTextEdit, QListWidget,
    QButtonGroup,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

STYLE = """
QMainWindow, QStackedWidget {
    background-color: #090909;
}
QLabel {
    color: #D4AF37;
}
QFrame#sidebar {
    background-color: #111111;
    border-radius: 12px;
}
QPushButton {
    background-color: #B89435;
    color: black;
    border: none;
    border-radius: 8px;
    padding: 12px;
    font-weight: bold;
}
QPushButton:hover {
    background-color: #E5C76B;
}
QPushButton:checked {
    background-color: #F2D98A;
}
QLineEdit, QTextEdit, QListWidget {
    background-color: #191919;
    color: white;
    border: 1px solid #A88932;
    border-radius: 10px;
    padding: 12px;
    font-size: 14px;
}
QListWidget::item:selected {
    background-color: #B89435;
    color: black;
}
"""


class KairoAI(QMainWindow):
    def init(self):
        super().init()

        self.setWindowTitle("KAIRO AI")
        self.resize(1100, 700)
        self.setMinimumSize(850, 550)
        self.setStyleSheet(STYLE)

        main = QWidget()
        self.setCentralWidget(main)
        layout = QHBoxLayout(main)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(15)

        layout.addWidget(self._build_sidebar())

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_home_page())      # 0
        self.pages.addWidget(self._build_chat_page())      # 1
        self.pages.addWidget(self._build_tasks_page())     # 2
        self.pages.addWidget(self._build_notes_page())     # 3
        self.pages.addWidget(self._build_settings_page())  # 4
        layout.addWidget(self.pages, 1)

        self.nav_buttons[0].setChecked(True)

    # ---------- Sidebar ----------
    def _build_sidebar(self):
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)

        side = QVBoxLayout(sidebar)
        side.setContentsMargins(15, 20, 15, 20)
        side.setSpacing(10)

        logo = QLabel("KAIRO AI")
        logo.setFont(QFont("Arial", 22, QFont.Weight.Bold))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side.addWidget(logo)
        side.addSpacing(30)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = []

        for index, name in enumerate(
            ["Home", "AI Chat", "My Tasks", "My Notes", "Settings"]
        ):
            btn = QPushButton(name)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda checked=False, i=index: self.pages.setCurrentIndex(i)
            )
            self.nav_group.addButton(btn)
            self.nav_buttons.append(btn)
            side.addWidget(btn)

        side.addStretch()

        version = QLabel("KAIRO AI  |  Version 1.0")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        version.setStyleSheet("color: #8C702B; font-size: 11px;")
        side.addWidget(version)

        return sidebar

    # ---------- Helpers ----------
    @staticmethod
    def _title(text, size=25):
        label = QLabel(text)
        label.setFont(QFont("Arial", size, QFont.Weight.Bold))
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return label

    # ---------- Home ----------
    def _build_home_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 30, 20, 30)

        subtitle = QLabel("Your intelligent personal assistant")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color: #AAAAAA;")
        welcome = QLabel("Hello! I am KAIRO AI.\nHow can I help you today?")
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome.setWordWrap(True)
        welcome.setFont(QFont("Arial", 17))
        welcome.setStyleSheet(
            "background-color: #151515;"
            "border: 1px solid #8C702B;"
            "border-radius: 15px;"
            "padding: 35px;"
            "color: #E5C76B;"
        )

        start = QPushButton("START CHATTING")
        start.setCursor(Qt.CursorShape.PointingHandCursor)
        start.clicked.connect(lambda: self._go_to(1))

        lay.addSpacing(30)
        lay.addWidget(self._title("WELCOME TO KAIRO AI"))
        lay.addWidget(subtitle)
        lay.addStretch()
        lay.addWidget(welcome)
        lay.addStretch()
        lay.addWidget(start)
        return page

    def _go_to(self, index):
        self.pages.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)

    # ---------- Chat ----------
    def _build_chat_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 30, 20, 30)

        lay.addWidget(self._title("AI CHAT"))

        self.chat_view = QTextEdit()
        self.chat_view.setReadOnly(True)
        self.chat_view.setHtml(
            "<p style='color:#E5C76B;'><b>KAIRO:</b> "
            "Hello! I am KAIRO AI. How can I help you today?</p>"
        )
        lay.addWidget(self.chat_view, 1)

        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Ask KAIRO anything...")
        self.chat_input.returnPressed.connect(self.send_message)

        send = QPushButton("SEND")
        send.setCursor(Qt.CursorShape.PointingHandCursor)
        send.clicked.connect(self.send_message)

        row = QHBoxLayout()
        row.addWidget(self.chat_input, 1)
        row.addWidget(send)
        lay.addLayout(row)
        return page

    def send_message(self):
        question = self.chat_input.text().strip()
        if not question:
            return

        safe = html.escape(question)
        self.chat_view.append(
            f"<p style='color:#FFFFFF;'><b>You:</b> {safe}</p>"
        )
        self.chat_view.append(
            "<p style='color:#E5C76B;'><b>KAIRO:</b> "
            "Your message has been received!</p>"
        )
        self.chat_input.clear()

    # ---------- Tasks ----------
    def _build_tasks_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 30, 20, 30)

        lay.addWidget(self._title("MY TASKS"))

        self.task_list = QListWidget()
        lay.addWidget(self.task_list, 1)

        self.task_input = QLineEdit()
        self.task_input.setPlaceholderText("New task...")
        self.task_input.returnPressed.connect(self.add_task)

        add = QPushButton("ADD")
        add.clicked.connect(self.add_task)

        delete = QPushButton("DELETE SELECTED")
        delete.clicked.connect(self.delete_task)

        row = QHBoxLayout()
        row.addWidget(self.task_input, 1)
        row.addWidget(add)
        row.addWidget(delete)
        lay.addLayout(row)
        return page

    def add_task(self):
        text = self.task_input.text().strip()
        if text:
            self.task_list.addItem(text)
            self.task_input.clear()

    def delete_task(self):
        for item in self.task_list.selectedItems():
            self.task_list.takeItem(self.task_list.row(item))

    # ---------- Notes ----------
    def _build_notes_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 30, 20, 30)

        lay.addWidget(self._title("MY NOTES"))

        self.notes_edit = QTextEdit()
        self.notes_edit.setPlaceholderText("Write your notes here...")
        lay.addWidget(self.notes_edit, 1)
        return page

    # ---------- Settings ----------
    def _build_settings_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 30, 20, 30)
        lay.addWidget(self._title("SETTINGS"))
        info = QLabel("Settings will be available in a future version.")
        info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        info.setStyleSheet("color: #AAAAAA;")
        lay.addStretch()
        lay.addWidget(info)
        lay.addStretch()
        return page


def main():
    app = QApplication(sys.argv)
    window = KairoAI()
    window.show()
    sys.exit(app.exec())


if name == "main":
    main()