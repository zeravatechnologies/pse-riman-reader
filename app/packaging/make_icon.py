import sys
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor, QFont
from PySide6.QtCore import Qt
app = QGuiApplication(sys.argv)
img = QImage(256, 256, QImage.Format_ARGB32); img.fill(QColor("#1f3a5f"))
p = QPainter(img); p.setPen(QColor("white")); f = QFont("Sans", 110, QFont.Bold); p.setFont(f)
p.drawText(img.rect(), Qt.AlignCenter, "ζ"); p.setFont(QFont("Sans", 26, QFont.Bold))
p.drawText(0, 190, 256, 60, Qt.AlignCenter, "RIMAN"); p.end()
img.save(sys.argv[1])
