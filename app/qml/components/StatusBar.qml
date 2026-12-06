import QtQuick
import QtQuick.Layouts

Rectangle {
    id: bar
    implicitHeight: 30
    color: controller.theme.surface
    border.color: controller.theme.border
    border.width: 0

    Rectangle {
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        height: 1
        color: controller.theme.border
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        spacing: 8

        Rectangle {
            width: 7
            height: 7
            radius: 4
            color: controller.sunshineStatus === "running" ? controller.theme.good
                 : controller.sunshineStatus === "error" ? controller.theme.bad
                 : controller.theme.warn
        }
        Text {
            text: "Sunshine " + (controller.sunshineStatus || "unknown")
            color: controller.theme.textDim
            font.pixelSize: 11
        }
        Text { text: "·"; color: controller.theme.textFaint; font.pixelSize: 11 }
        Text {
            text: controller.streamLive ? "stream live" : "idle"
            color: controller.streamLive ? controller.theme.good : controller.theme.textDim
            font.pixelSize: 11
        }
        Text { text: "·"; color: controller.theme.textFaint; font.pixelSize: 11 }
        Text {
            text: (controller.displayMode === "only" ? "Client only"
                 : controller.displayMode === "extended" ? "Extended" : "Idle")
                  + " · " + (controller.resolution || "auto")
            color: controller.theme.textDim
            font.pixelSize: 11
        }
        Item { Layout.fillWidth: true }
        Text {
            text: controller.lastError
            visible: controller.lastError !== ""
            color: controller.theme.bad
            font.pixelSize: 11
            elide: Text.ElideRight
            Layout.maximumWidth: 520
        }
    }
}
