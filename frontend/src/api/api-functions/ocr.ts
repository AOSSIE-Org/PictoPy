import { ocrEndpoints } from '../apiEndpoints';
import { apiClient } from '../axiosConfig';
import { OCRStatusResponse, OCRExtractResponse } from '@/types/ocr';

export interface ExtractImageOCRParams {
  image_id?: string;
  image_path?: string;
}

/** Check OCR status and available engine capabilities. */
export const fetchOCRStatus = async (): Promise<OCRStatusResponse> => {
  const response = await apiClient.get<OCRStatusResponse>(ocrEndpoints.status);
  return response.data;
};

/** Extract text from an image by image_id or filesystem path in real-time. */
export const extractImageOCR = async (
  params: ExtractImageOCRParams,
  options?: { signal?: AbortSignal },
): Promise<OCRExtractResponse> => {
  const response = await apiClient.post<OCRExtractResponse>(
    ocrEndpoints.extract,
    params,
    { signal: options?.signal },
  );
  return response.data;
};
