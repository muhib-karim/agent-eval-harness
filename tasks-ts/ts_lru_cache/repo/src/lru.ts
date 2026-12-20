export class LRUCache<K, V> {
  private readonly capacity: number;
  private readonly map: Map<K, V>;

  constructor(capacity: number) {
    void capacity;
    throw new Error("not implemented");
  }

  get size(): number {
    return this.map.size;
  }

  get(key: K): V | undefined {
    // TODO: implement get and recency tracking.
    void key;
    return undefined;
  }

  set(key: K, value: V): void {
    // TODO: implement set and LRU eviction.
    void key;
    void value;
  }

  has(key: K): boolean {
    return this.map.has(key);
  }

  delete(key: K): boolean {
    return this.map.delete(key);
  }

  clear(): void {
    this.map.clear();
  }

  keys(): K[] {
    return [...this.map.keys()];
  }
}
