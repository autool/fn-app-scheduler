import { createApp } from "vue";
import {
  Alert, Button, Card, Checkbox, CheckboxGroup, ColorPicker, ConfigProvider, DatePicker, Descriptions,
  DescriptionsItem, Drawer, Dropdown, Empty, Form, FormItem, Input, InputNumber, InputPassword, Layout, LayoutContent,
  LayoutSider, Menu, MenuItem, Modal, Pagination, RadioButton, RadioGroup, Segmented,
  Select, Slider, Spin, Switch, Table, Tag, TimePicker, Upload
} from "antdv-next";
import "antdv-next/dist/reset.css";
import "./style.css";
import App from "./App.vue";

const app = createApp(App);
const components = {
  Alert, Button, Card, Checkbox, CheckboxGroup, ColorPicker, ConfigProvider, DatePicker, Descriptions,
  DescriptionsItem, Drawer, Dropdown, Empty, Form, FormItem, Input, InputNumber, InputPassword, Layout, LayoutContent,
  LayoutSider, Menu, MenuItem, Modal, Pagination, RadioButton, RadioGroup, Segmented,
  Select, Slider, Spin, Switch, Table, Tag, TimePicker, Upload
};
for (const [name, component] of Object.entries(components)) {
  app.component("A" + name, component);
}
app.mount("#app");
