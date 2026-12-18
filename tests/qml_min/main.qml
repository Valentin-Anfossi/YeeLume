import QtQuick
import QtQuick.Controls

ApplicationWindow {
    id: root
    width: 400; height: 300; visible: true; title: "min"
    ListView {
        anchors.fill: parent
        model: backend.bulbsModel
        delegate: Text { text: model.name + " " + (model.power ? "ON" : "OFF") }
    }
}
