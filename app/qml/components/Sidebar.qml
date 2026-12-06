import QtQuick
import QtQuick.Layouts

Rectangle {
    id: sidebar
    property int current: 0
    signal navigate(int index)

    color: controller.theme.surface
    border.color: controller.theme.border
    border.width: 0

    Rectangle {
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: 1
        color: controller.theme.border
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 2

        Item { implicitHeight: 8 }

        Text {
            text: "Sunbeam"
            color: controller.theme.text
            font.pixelSize: 16
            font.bold: true
            Layout.leftMargin: 8
        }
        Item { implicitHeight: 10 }

        Repeater {
            model: [
                { label: "Overview",  section: "Operate" },
                { label: "Display",   section: "" },
                { label: "Streaming", section: "" },
                { label: "Pairing",   section: "Clients" },
                { label: "Input",     section: "" },
                { label: "Network",   section: "System" },
                { label: "Telemetry", section: "" }
            ]
            delegate: ColumnLayout {
                required property var modelData
                required property int index
                Layout.fillWidth: true
                spacing: 2

                Text {
                    visible: modelData.section !== ""
                    text: modelData.section
                    color: controller.theme.textFaint
                    font.pixelSize: 10
                    font.letterSpacing: 1
                    font.bold: true
                    Layout.leftMargin: 8
                    Layout.topMargin: index === 0 ? 0 : 10
                    Layout.bottomMargin: 2
                }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 44
                    radius: 7
                    color: sidebar.current === index ? controller.theme.surfaceAlt : "transparent"
                    border.color: activeFocus ? controller.theme.accent
                        : sidebar.current === index ? controller.theme.border : "transparent"
                    border.width: activeFocus ? 2 : 1
                    activeFocusOnTab: true

                    Accessible.role: Accessible.PageTab
                    Accessible.name: modelData.label
                    Accessible.selected: sidebar.current === index

                    Keys.onReturnPressed: sidebar.navigate(index)
                    Keys.onSpacePressed: sidebar.navigate(index)

                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData.label
                        color: sidebar.current === index ? controller.theme.text : controller.theme.textDim
                        font.pixelSize: 13
                        font.bold: sidebar.current === index
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onPressed: parent.forceActiveFocus()
                        onClicked: sidebar.navigate(index)
                    }
                }
            }
        }

        Item { Layout.fillHeight: true }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: controller.theme.border
            Layout.bottomMargin: 8
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 44
            radius: 7
            color: sidebar.current === 7 ? controller.theme.surfaceAlt : "transparent"
            border.color: activeFocus ? controller.theme.accent
                : sidebar.current === 7 ? controller.theme.border : "transparent"
            border.width: activeFocus ? 2 : 1
            activeFocusOnTab: true

            Accessible.role: Accessible.PageTab
            Accessible.name: "Settings"
            Accessible.selected: sidebar.current === 7

            Keys.onReturnPressed: sidebar.navigate(7)
            Keys.onSpacePressed: sidebar.navigate(7)

            Text {
                anchors.left: parent.left
                anchors.leftMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                text: "Settings"
                color: sidebar.current === 7 ? controller.theme.text : controller.theme.textDim
                font.pixelSize: 13
                font.bold: sidebar.current === 7
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onPressed: parent.forceActiveFocus()
                onClicked: sidebar.navigate(7)
            }
        }
    }
}
