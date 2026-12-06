import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Item {
    id: root
    property var field
    Layout.fillWidth: true
    implicitHeight: Math.max(textColumn.implicitHeight, control.implicitHeight) + 8

    ColumnLayout {
        id: textColumn
        anchors.left: parent.left
        anchors.right: control.left
        anchors.verticalCenter: parent.verticalCenter
        anchors.rightMargin: 16
        spacing: 2
        Text {
            text: root.field.label
            color: controller.theme.text
            font.pixelSize: 13
        }
        Text {
            text: root.field.help
            visible: text !== ""
            color: controller.theme.textFaint
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
    }

    Item {
        id: control
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        implicitWidth: 200
        implicitHeight: 44

        ComboBox {
            visible: root.field.kind === "choice"
            anchors.fill: parent
            model: root.field.options
            Component.onCompleted: {
                var i = root.field.options.indexOf(root.field.value)
                currentIndex = i >= 0 ? i : 0
            }
            onActivated: controller.saveSunSetting(root.field.key, currentText)
        }

        Toggle {
            visible: root.field.kind === "toggle"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            checked: root.field.value === "true"
            onToggled: function (value) { controller.saveSunSetting(root.field.key, value ? "true" : "false") }
        }

        TextField {
            visible: root.field.kind === "number" || root.field.kind === "text"
            anchors.fill: parent
            text: root.field.value
            selectByMouse: true
            onEditingFinished: controller.saveSunSetting(root.field.key, text)
        }
    }
}
