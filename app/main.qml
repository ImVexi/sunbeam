import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "qml/components"
import "qml/pages"

ApplicationWindow {
    id: window
    width: 1180
    height: 780
    minimumWidth: 980
    minimumHeight: 640
    visible: true
    title: "Sunbeam"
    color: controller.theme.bg

    background: Rectangle {
        color: controller.theme.bg

        GlassBackdrop {
            anchors.fill: parent
            visible: controller.theme.glass === true
        }
    }

    property int page: controller.startPage

    Component.onCompleted: controller.refresh()

    Timer {
        interval: 4000
        running: true
        repeat: true
        onTriggered: controller.refresh()
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            Sidebar {
                Layout.preferredWidth: 232
                Layout.fillHeight: true
                current: window.page
                onNavigate: function (index) { window.page = index }
            }

            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: window.page

                ScrollView {
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    OverviewPage { width: parent.width - 2 }
                }
                ScrollView {
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    DisplayPage { width: parent.width - 2 }
                }
                ScrollView {
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    StreamingPage { width: parent.width - 2 }
                }
                ScrollView {
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    PairingPage { width: parent.width - 2 }
                }
                ScrollView {
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    InputPage { width: parent.width - 2 }
                }
                ScrollView {
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    NetworkPage { width: parent.width - 2 }
                }
                ScrollView {
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    TelemetryPage { width: parent.width - 2 }
                }
                SettingsPage { }
            }
        }

        StatusBar { Layout.fillWidth: true }
    }
}
