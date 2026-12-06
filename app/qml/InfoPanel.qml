import QtQuick

Rectangle {
    id: panel
    property string bodyText: "collecting telemetry…"
    color: "#0b0d10"

    Column {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: 64
        spacing: 28

        Text {
            text: "Sunbeam — live telemetry"
            color: "#5c6470"
            font.pixelSize: 22
            font.letterSpacing: 2
        }

        Text {
            width: parent.width
            text: panel.bodyText
            color: "#e8edf5"
            font.pixelSize: 40
            font.family: "monospace"
            wrapMode: Text.Wrap
            lineHeight: 1.4
        }

        Text {
            width: parent.width
            text: "This screen is display-only. Input belongs to the Client. Switch mode from the Client or the app to regain control."
            color: "#4a515c"
            font.pixelSize: 18
            wrapMode: Text.Wrap
        }
    }
}
