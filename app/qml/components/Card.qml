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

    // Light catching the top of the pane: a soft sheen fading down, and a bright rim.
    // This is what makes a translucent pane read as glass rather than as a grey box.
    // Colours are Qt order, #AARRGGBB.
    Rectangle {
        anchors.fill: parent
        anchors.margins: 1
        radius: card.radius - 1
        visible: controller.theme.glass === true
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#38ffffff" }
            GradientStop { position: 0.35; color: "#0cffffff" }
            GradientStop { position: 1.0; color: "#00ffffff" }
        }
    }
    Rectangle {
        anchors.top: parent.top
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: 1
        width: parent.width - card.radius * 2
        height: 1
        visible: controller.theme.glass === true
        color: "#99ffffff"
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
