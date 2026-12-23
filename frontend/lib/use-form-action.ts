"use client";

import { type FormEvent, startTransition, useActionState } from "react";

import { type ActionState, IDLE } from "./action-state";

/**
 * `useActionState` for a form, without React 19's automatic form reset.
 *
 * A form whose `action` is a function is cleared once the action
 * settles, so a wrong password would also wipe the username. Submitting
 * through `onSubmit` keeps what the user typed; forms that want a reset
 * after success do it themselves.
 */
export function useFormAction(
  action: (prev: ActionState, form: FormData) => Promise<ActionState>,
): [ActionState, (event: FormEvent<HTMLFormElement>) => void, boolean] {
  const [state, dispatch, pending] = useActionState(action, IDLE);
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    // With the button pressed: a form may have two that save.
    const button = (event.nativeEvent as SubmitEvent).submitter;
    const form = new FormData(event.currentTarget, button);
    startTransition(() => dispatch(form));
  };
  return [state, onSubmit, pending];
}
