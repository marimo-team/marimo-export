import type { JsonValue } from "./portable-json";

export function isStringValue<Value>(value: Value): value is Value & string {
  return typeof value === "string";
}

function isNumberValue<Value>(value: Value): value is Value & number {
  return typeof value === "number";
}

export function isJsonArray(value: JsonValue | undefined): value is ReadonlyArray<JsonValue> {
  return Array.isArray(value);
}

export function isJsonString(value: JsonValue | undefined): value is string {
  return isStringValue(value);
}

export function isJsonNumber(value: JsonValue | undefined): value is number {
  return isNumberValue(value);
}

export function isRecordValue<Value>(value: Value): value is Value & object {
  return (
    value !== null &&
    !Array.isArray(value) &&
    Object.prototype.toString.call(value) === "[object Object]"
  );
}
