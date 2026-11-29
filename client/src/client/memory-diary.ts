import { accountStorageKey } from './account-storage';

export type DiaryEntry = { id: string; day: string; body: string; created: number };

// Each note has its own primary key. Separate windows can append without replacing a day's entries.
function openDiary(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(accountStorageKey('tebb.memory.diary'), 1);
    request.onupgradeneeded = () => request.result.createObjectStore('entries', {keyPath: 'id'});
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function readDiary(): Promise<DiaryEntry[]> {
  const db = await openDiary();
  try {
    const entries = await new Promise<DiaryEntry[]>((resolve, reject) => {
      const request = db.transaction('entries').objectStore('entries').getAll();
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    return entries.sort((a,b) => b.day.localeCompare(a.day) || b.created-a.created);
  } finally { db.close(); }
}

export async function saveDiary(note: DiaryEntry): Promise<void> {
  const db = await openDiary();
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction('entries','readwrite');
      tx.objectStore('entries').put(note);
      tx.oncomplete = () => resolve();
      tx.onabort = () => reject(tx.error || Error('日记保存未完成'));
    });
  } finally { db.close(); }
}
