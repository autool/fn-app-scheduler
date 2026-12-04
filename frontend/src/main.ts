import { createApp } from "vue";
import {
  Alert, Button, Card, Checkbox, CheckboxGroup, ConfigProvider, Descriptions,
  DescriptionsItem, Drawer, Empty, Form, FormItem, Input, InputNumber, Layout, LayoutContent,
  LayoutSider, Menu, MenuItem, Modal, Pagination, RadioButton, RadioGroup, Segmented,
  Select, Spin, Switch, Table, Tag
} from "antdv-next";
import "antdv-next/dist/reset.css";
import "./style.css";
import App from "./App.vue";

const app = createApp(App);
const components = {
  Alert, Button, Card, Checkbox, CheckboxGroup, ConfigProvider, Descriptions,
  DescriptionsItem, Drawer, Empty, Form, FormItem, Input, InputNumber, Layout, LayoutContent,
  LayoutSider, Menu, MenuItem, Modal, Pagination, RadioButton, RadioGroup, Segmented,
  Select, Spin, Switch, Table, Tag
};
for (const [name, component] of Object.entries(components)) {
  app.component("A" + name, component);
}
app.mount("#app");
