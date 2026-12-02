import { useQuery } from '@tanstack/react-query';
import { fetchMeshes } from '../api/client';

export function useMeshes(uploadId, classes = [1, 2, 3]) {
  const classKey = Array.isArray(classes) ? classes.join(',') : classes;
  return useQuery({
    queryKey: ['meshes', uploadId, classKey],
    queryFn: () => fetchMeshes(uploadId, classes),
    staleTime: 5 * 60 * 1000,
    enabled: !!uploadId,
  });
}

export default useMeshes;
