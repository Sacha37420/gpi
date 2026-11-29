import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';

@Component({
  imports: [ CommonModule ],
  standalone: true,
  templateUrl: './{{name}}.component.html',
  styleUrls: ['./{{name}}.component.scss'],
})
export class {{nameUpperCase}}Component implements OnInit {
  constructor() {}

  ngOnInit(): void {}

  
}
