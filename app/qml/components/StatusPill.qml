import QtQuick

Rectangle {
    id: pill
    property string label: ""
    property color tone: controller.theme.textDim

    implicitWidth: textItem.implicitWidth + 20
    implicitHeight: 24
    radius: 12
    color: Qt.rgba(tone.r, tone.g, tone.b, 0.14)
    border.color: Qt.rgba(tone.r, tone.g, tone.b, 0.45)
    border.width: 1

    Text {
        id: textItem
        anchors.centerIn: parent
        text: pill.label
        color: pill.tone
        font.pixelSize: 11
        font.bold: true
        font.letterSpacing: 0.4
    }
}
