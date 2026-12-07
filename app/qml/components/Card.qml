import QtQuick
import QtQuick.Layouts

Rectangle {
    id: card
    property string heading: ""
    property string hint: ""
    default property alias content: body.data

    Layout.fillWidth: true
    implicitHeight: layout.implicitHeight + 32
    radius: controller.theme.radius
    color: controller.theme.surface
    border.color: controller.theme.border
    border.width: 1

    // The hairline along the top edge is what makes a translucent pane read as glass
    // rather than as a grey box.
    Rectangle {
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.margins: 1
        height: 1
        radius: card.radius
        color: "#ffffff33"
        visible: controller.theme.glass === true
    }

    ColumnLayout {
        id: layout
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 16
        spacing: 12

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 3
            visible: card.heading !== "" || card.hint !== ""
            Text {
                text: card.heading
                visible: card.heading !== ""
                color: controller.theme.text
                font.pixelSize: 15
                font.bold: true
            }
            Text {
                text: card.hint
                visible: card.hint !== ""
                color: controller.theme.textDim
                font.pixelSize: 12
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        ColumnLayout {
            id: body
            Layout.fillWidth: true
            spacing: 10
        }
    }
}
