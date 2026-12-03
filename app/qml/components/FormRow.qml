import QtQuick
import QtQuick.Layouts

Item {
    id: row
    property string label: ""
    property string description: ""
    default property alias control: slot.data

    Layout.fillWidth: true
    implicitHeight: Math.max(textColumn.implicitHeight, slot.implicitHeight) + 4

    ColumnLayout {
        id: textColumn
        anchors.left: parent.left
        anchors.right: slot.left
        anchors.verticalCenter: parent.verticalCenter
        anchors.rightMargin: 16
        spacing: 2
        Text {
            text: row.label
            color: controller.theme.text
            font.pixelSize: 13
        }
        Text {
            text: row.description
            visible: row.description !== ""
            color: controller.theme.textFaint
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
    }

    RowLayout {
        id: slot
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8
    }
}
