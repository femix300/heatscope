import type { PaginationMetaModel } from '../../api/generated/types.gen';

export interface Page<T> {
  items: T[];
  pagination: PaginationMetaModel;
}
