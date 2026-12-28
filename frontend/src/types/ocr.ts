export interface OCRTextLine {
  text: string;
  confidence?: number | null;
  box?: number[] | null;
}

export interface OCRExtractData {
  image_id?: string | null;
  text: string;
  lines: OCRTextLine[];
  engine_used: string;
  cached: boolean;
}

export interface OCRExtractResponse {
  success: boolean;
  message: string;
  data?: OCRExtractData | null;
}

export interface OCRStatusData {
  available: boolean;
  active_engine?: string | null;
  supported_engines: string[];
  model_installed: boolean;
}

export interface OCRStatusResponse {
  success: boolean;
  message: string;
  data: OCRStatusData;
}
