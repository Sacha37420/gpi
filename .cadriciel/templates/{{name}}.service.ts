import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';
import { ApplicationConfigService } from 'layout/shared/core/config/application-config.service';

@Injectable({
  providedIn: 'root',
})
export class {{nameUpperCase}}Service {
  constructor(
    private httpClient: HttpClient,
    private applicationConfigService: ApplicationConfigService
  ) {}
  /** sample */
  public hello(): Observable<any> {
    return this.httpClient.get(
      this.applicationConfigService.getEndpointFor(`/hello`)
    );
  }
}
