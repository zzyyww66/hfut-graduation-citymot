// ==============================================================
// Atomic design system — single import surface.
// Every page should only touch these exports, never raw CSS classes.
// ==============================================================

export { Card, CardBody, CardHeader } from "./primitives/Card";
export { Badge } from "./primitives/Badge";
export { Button, IconButton } from "./primitives/Button";
export { Tabs, TabList, Tab, TabPanel } from "./primitives/Tabs";
export { Alert } from "./primitives/Alert";
export { PageHeader } from "./primitives/PageHeader";
export { Field, TextInput, Select, Textarea } from "./primitives/Field";
export { Drawer } from "./primitives/Drawer";
export { Tooltip } from "./primitives/Tooltip";
export { EmptyState } from "./primitives/EmptyState";
export { Skeleton } from "./primitives/Skeleton";
export { KbdHint } from "./primitives/KbdHint";

// Semantic (domain-aware) components
export { EventTypeChip, EVENT_TYPE_META, getEventTypeMeta } from "./semantic/EventTypeChip";
export type { EventTypeKey } from "./semantic/EventTypeChip";
export { StatusDot } from "./semantic/StatusDot";
export type { StatusTone } from "./semantic/StatusDot";
export { HealthTrafficLight } from "./semantic/HealthTrafficLight";
export { CoverageLamp } from "./semantic/CoverageLamp";
export { FocusModePill } from "./semantic/FocusModePill";
export { PolicyShield } from "./semantic/PolicyShield";
export { RelativeTime } from "./semantic/RelativeTime";
export { MetricCard } from "./semantic/MetricCard";
export { Sparkline } from "./semantic/Sparkline";
export { Donut } from "./semantic/Donut";
export { HealthBar } from "./semantic/HealthBar";
