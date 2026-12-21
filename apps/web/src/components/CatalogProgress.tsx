import styles from './CatalogProgress.module.css'

export function CatalogProgress() {
  return (
    <span className={styles.progress}>
      <i className={styles.spinner} aria-hidden="true" />
      Публикуем каталог…
    </span>
  )
}
