import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import ".."
import "../components"

Item {
    id: page
    property int category: 1

    readonly property var categories: [
        { label: "General", note: "Behaviour of the app itself." },
        { label: "Appearance", note: "Themes and interface density." },
        { label: "Profiles", note: "Per-device layout assumptions." },
        { label: "Service", note: "The Sunshine service this app drives." },
        { label: "Advanced", note: "Diagnostics and file locations." }
    ]

    FileDialog {
        id: themeDialog
        title: "Import a theme"
        nameFilters: ["Theme files (*.json)"]
        onAccepted: {
            var result = controller.importTheme(selectedFile.toString())
            if (result !== "") controller.lastError = result
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            Layout.preferredWidth: 220
            Layout.fillHeight: true
            color: "transparent"

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 20
                spacing: 4

                Text {
                    text: "Settings"
                    color: controller.theme.text
                    font.pixelSize: 24
                    font.bold: true
                    Layout.bottomMargin: 12
                }

                Repeater {
                    model: page.categories
                    delegate: Rectangle {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        implicitHeight: 34
                        radius: 7
                        color: page.category === index ? controller.theme.surfaceAlt : "transparent"

                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: 10
                            anchors.verticalCenter: parent.verticalCenter
                            text: modelData.label
                            color: page.category === index ? controller.theme.text : controller.theme.textDim
                            font.pixelSize: 13
                            font.bold: page.category === index
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: page.category = index
                        }
                    }
                }

                Item { Layout.fillHeight: true }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "transparent"

            ColumnLayout {
                id: section
                anchors.fill: parent
                anchors.margins: 28
                spacing: 16

                Text {
                    text: page.categories[page.category].label
                    color: controller.theme.text
                    font.pixelSize: 20
                    font.bold: true
                }
                Text {
                    text: page.categories[page.category].note
                    color: controller.theme.textDim
                    font.pixelSize: 12
                    Layout.bottomMargin: 4
                }

                // ---------------------------------------------------- General
                ColumnLayout {
                    visible: page.category === 0
                    Layout.fillWidth: true
                    spacing: 16
                    Card {
                        heading: "Refresh"
                        hint: "The interface polls the machine every four seconds while open."
                        FormRow {
                            label: "Refresh now"
                            AppButton { text: "Refresh"; onClicked: controller.refresh() }
                        }
                    }
                    Card {
                        heading: "About"
                        FormRow {
                            label: "Application"
                            Text { text: "iPad Bridge"; color: controller.theme.text; font.pixelSize: 13 }
                        }
                        FormRow {
                            label: "Role"
                            Text { text: "Controls Sunshine and the KWin virtual display"; color: controller.theme.textDim; font.pixelSize: 12 }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }

                // ------------------------------------------------- Appearance
                ColumnLayout {
                    visible: page.category === 1
                    Layout.fillWidth: true
                    spacing: 16
                    Card {
                        heading: "Theme"
                        hint: "Applies immediately. Custom themes are JSON files kept in your config folder."
                        Repeater {
                            model: controller.themes
                            delegate: FormRow {
                                required property var modelData
                                label: modelData.name
                                description: modelData.builtin ? "Built in" : "Custom"
                                RowLayout {
                                    spacing: 8
                                    AppButton {
                                        text: controller.themeId === modelData.id ? "Selected" : "Use"
                                        primary: controller.themeId === modelData.id
                                        enabled: controller.themeId !== modelData.id
                                        onClicked: controller.setTheme(modelData.id)
                                    }
                                    AppButton {
                                        text: "Remove"
                                        danger: true
                                        visible: !modelData.builtin
                                        onClicked: controller.deleteTheme(modelData.id)
                                    }
                                }
                            }
                        }
                    }
                    Card {
                        heading: "Add a theme"
                        hint: "Import a JSON theme file, or open the folder and drop one in."
                        FormRow {
                            label: "Import"
                            description: "Validated before it is copied in; a broken file is refused with the reason."
                            RowLayout {
                                spacing: 8
                                AppButton { text: "Import theme…"; primary: true; onClicked: themeDialog.open() }
                                AppButton { text: "Open folder"; onClicked: controller.openThemesFolder() }
                            }
                        }
                        FormRow {
                            label: "Starter file"
                            description: "Write an example with every colour field filled in, then edit it."
                            AppButton { text: "Create example"; onClicked: controller.createExampleTheme() }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }

                // --------------------------------------------------- Profiles
                ColumnLayout {
                    visible: page.category === 2
                    Layout.fillWidth: true
                    spacing: 16
                    Card {
                        heading: "Device profile"
                        hint: "Chosen per connected client; the id comes from the device itself."
                        FormRow {
                            label: "Current"
                            Text { text: controller.profileDisplayName || "Unknown device"; color: controller.theme.text; font.pixelSize: 13 }
                        }
                        Repeater {
                            model: controller.profileDisplayNames ? Object.keys(controller.profileDisplayNames) : []
                            delegate: FormRow {
                                required property var modelData
                                label: controller.profileDisplayNames[modelData]
                                AppButton {
                                    text: controller.currentProfileId === modelData ? "Selected" : "Use"
                                    primary: controller.currentProfileId === modelData
                                    onClicked: controller.setProfile(modelData)
                                }
                            }
                        }
                    }
                    Card {
                        heading: "Toggles"
                        FormRow {
                            label: "Large touch targets"
                            Toggle {
                                checked: controller.profileToggles.large_targets === true
                                onToggled: function (value) { controller.setToggle("large_targets", value) }
                            }
                        }
                        FormRow {
                            label: "Gesture remap"
                            Toggle {
                                checked: controller.profileToggles.gesture_remap === true
                                onToggled: function (value) { controller.setToggle("gesture_remap", value) }
                            }
                        }
                        FormRow {
                            label: "Shaded corners"
                            Toggle {
                                checked: controller.profileToggles.shaded_corners === true
                                onToggled: function (value) { controller.setToggle("shaded_corners", value) }
                            }
                        }
                        FormRow {
                            label: "Floating button"
                            Toggle {
                                checked: controller.profileToggles.floating_button === true
                                onToggled: function (value) { controller.setToggle("floating_button", value) }
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }

                // ---------------------------------------------------- Service
                ColumnLayout {
                    visible: page.category === 3
                    Layout.fillWidth: true
                    spacing: 16
                    Card {
                        heading: "Sunshine"
                        FormRow {
                            label: "State"
                            StatusPill {
                                label: (controller.sunshineStatus || "unknown").toUpperCase()
                                tone: controller.sunshineStatus === "running" ? controller.theme.good : controller.theme.warn
                            }
                        }
                        FormRow {
                            label: "Restart"
                            description: "Applies any configuration changes made on the Streaming page."
                            RowLayout {
                                spacing: 8
                                AppButton { text: "Restart"; primary: true; onClicked: controller.restartSunshine() }
                                AppButton { text: "Open log"; onClicked: controller.openSunshineLog() }
                            }
                        }
                    }
                    Card {
                        heading: "Files"
                        FormRow {
                            label: "Config"
                            Text { text: controller.sunshineConfigPath; color: controller.theme.textDim; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.maximumWidth: 380 }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }

                // --------------------------------------------------- Advanced
                ColumnLayout {
                    visible: page.category === 4
                    Layout.fillWidth: true
                    spacing: 16
                    Card {
                        heading: "Privileged helper"
                        hint: "Switches display connectors below the compositor, where KWin cannot ignore it."
                        FormRow {
                            label: "Helper"
                            StatusPill {
                                label: controller.helperAvailable ? "INSTALLED" : "MISSING"
                                tone: controller.helperAvailable ? controller.theme.good : controller.theme.bad
                            }
                        }
                    }
                    Card {
                        heading: "Locations"
                        FormRow {
                            label: "Themes"
                            Text { text: controller.themeDir; color: controller.theme.textDim; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.maximumWidth: 380 }
                        }
                        FormRow {
                            label: "App config"
                            Text { text: controller.configDir; color: controller.theme.textDim; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.maximumWidth: 380 }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }
    }
}
