"use client";

import { Alert } from "@heroui/react";

/** The one way a form shows its outcome. */
export function FormAlert({
  error,
  success,
}: {
  error?: string | null;
  success?: string | null;
}) {
  if (!error && !success) return null;
  return (
    <Alert status={error ? "danger" : "success"}>
      <Alert.Indicator />
      <Alert.Content>
        <Alert.Description>{error ?? success}</Alert.Description>
      </Alert.Content>
    </Alert>
  );
}
