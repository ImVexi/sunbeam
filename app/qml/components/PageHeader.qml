import QtQuick
import QtQuick.Layouts

Item {
    id: header
    property string title: ""
    property string subtitle: ""
    default property alias actions: actionRow.data

    implicitHeight: Math.max(titleText.implicitHeight + subtitleText.implicitHeight + 6, 44)

    ColumnLayout {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        spacing: 4
        Text {
            id: titleText
            text: header.title
            color: controller.theme.text
            font.pixelSize: 24
            font.bold: true
        }
        Text {
            id: subtitleText
            text: header.subtitle
            visible: header.subtitle !== ""
            color: controller.theme.textDim
            font.pixelSize: 13
        }
    }

    RowLayout {
        id: actionRow
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8
    }
}
