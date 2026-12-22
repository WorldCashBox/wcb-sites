import type { ReactNode } from 'react'
import styles from './ProductsEditor.module.css'

export function CatalogTable({ selection, openColumn, children }: {
  selection?: ReactNode; openColumn?: boolean; children: ReactNode
}) {
  return <table className={styles.table}>
    <thead><tr>
      {selection && <th scope="col" className={styles.checkboxColumn}>{selection}</th>}
      <th scope="col">Товар</th>
      <th scope="col">{selection ? 'Категория' : 'Код'}</th>
      <th scope="col">Цена</th>
      <th scope="col">{selection ? 'Видимость' : 'На витрине'}</th>
      {openColumn && <th scope="col" className={styles.arrowColumn} aria-label="Открыть карточку" />}
    </tr></thead>
    <tbody>{children}</tbody>
  </table>
}
