import type { JsonValue } from "@marimo-team/portable-json";

function isPrimitiveWithPrototype<Value, Prototype>(value: Value, prototype: Prototype): boolean {
  const boxed = Object(value);
  return boxed !== value && Object.getPrototypeOf(boxed) === prototype;
}

export function isStringValue<Value>(value: Value): value is Value & string {
  return isPrimitiveWithPrototype(value, String.prototype);
}

function isNumberValue<Value>(value: Value): value is Value & number {
  return isPrimitiveWithPrototype(value, Number.prototype);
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
