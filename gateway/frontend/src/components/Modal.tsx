import { useLayoutEffect, useRef, type ReactNode } from 'react'

type ModalProps = {
  children: ReactNode
  titleId: string
  onClose: () => void
  className: string
  closeOnBackdrop?: boolean
  id?: string
}

export default function Modal({ children, titleId, onClose, className, closeOnBackdrop, id }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null)

  useLayoutEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    const opener = document.activeElement
    dialog.showModal()
    dialog.querySelector<HTMLElement>('[data-dialog-title]')?.focus()
    return () => {
      dialog.close()
      if (opener instanceof HTMLElement) opener.focus()
    }
  }, [])

  return (
    <dialog
      id={id}
      ref={ref}
      aria-labelledby={titleId}
      className={`max-h-[calc(100dvh_-_2rem)] bg-white text-gray-900 backdrop:bg-gray-950/60 ${className}`}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => {
        if (!closeOnBackdrop || event.target !== event.currentTarget) return
        const { left, right, top, bottom } = event.currentTarget.getBoundingClientRect()
        if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) onClose()
      }}
    >
      {children}
    </dialog>
  )
}
