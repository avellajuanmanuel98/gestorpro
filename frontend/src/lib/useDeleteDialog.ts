import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { getErrorMessage } from './errors'
import { toast } from '@/store/toastStore'

/** Estado + mutación para el diálogo de confirmación de borrado de una lista. */
export function useDeleteDialog<T, R = void>(remove: (item: T) => Promise<R>, invalidate: string,
                                            successMessage: (item: T, result: R) => string) {
  const queryClient = useQueryClient()
  const [target, setTarget] = useState<T | null>(null)
  const mutation = useMutation({
    mutationFn: () => remove(target as T),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: [invalidate] })
      toast.success(successMessage(target as T, result))
      setTarget(null)
    },
  })
  return {
    target,
    open: (item: T) => { mutation.reset(); setTarget(item) },
    close: () => setTarget(null),
    confirm: () => mutation.mutate(),
    loading: mutation.isPending,
    error: mutation.isError ? getErrorMessage(mutation.error) : null,
  }
}
